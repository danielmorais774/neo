use std::time::{Duration, Instant};
use tokio::io::{AsyncRead, AsyncReadExt};
use tokio::process::Command;
use tokio::sync::watch;

const MAX_JSON_BYTES: usize = 8 * 1024 * 1024;
const MAX_STDERR_BYTES: usize = 16 * 1024;
const CANCEL_GRACE: Duration = Duration::from_millis(500);

pub(super) enum Output {
    Json(i32, Vec<u8>),
    Interrupted,
    Unavailable,
}

pub(super) async fn execute(
    mut command: Command,
    deadline: Instant,
    mut cancel: watch::Receiver<bool>,
    on_start: impl FnOnce(),
) -> Output {
    if *cancel.borrow_and_update() || cancel.has_changed().is_err() || Instant::now() >= deadline {
        return Output::Interrupted;
    }
    let Ok(mut child) = command.spawn() else {
        return Output::Unavailable;
    };
    on_start();
    let pid = child.id().map(|id| id as libc::pid_t);
    let mut stdout = tokio::spawn(drain(
        child.stdout.take().expect("piped stdout"),
        MAX_JSON_BYTES,
    ));
    let mut stderr = tokio::spawn(drain(
        child.stderr.take().expect("piped stderr"),
        MAX_STDERR_BYTES,
    ));
    let stop = tokio::select! {
        biased;
        _ = cancel.changed() => None,
        _ = tokio::time::sleep_until(deadline.into()) => None,
        status = child.wait() => Some(status),
    };
    let interrupted = stop.is_none();
    let status = match stop {
        Some(status) => status.ok(),
        None => {
            if let Some(pid) = pid {
                // Argus handles SIGINT and reaps the workers before emitting JSON.
                signal(pid, libc::SIGINT);
            }
            match tokio::time::timeout(CANCEL_GRACE, child.wait()).await {
                Ok(status) => status.ok(),
                Err(_) => {
                    let workers = pid.map(terminate_tree).unwrap_or_default();
                    let _ = child.kill().await;
                    let _ = tokio::time::timeout(CANCEL_GRACE, wait_workers(&workers)).await;
                    None
                }
            }
        }
    };
    let drained = tokio::time::timeout(CANCEL_GRACE, async {
        tokio::join!(&mut stdout, &mut stderr)
    })
    .await;
    stdout.abort();
    stderr.abort();
    if let (Some(code), Ok((Ok(Ok(Some(bytes))), Ok(Ok(_))))) =
        (status.and_then(|status| status.code()), drained)
    {
        if code == 130 && bytes.is_empty() {
            return Output::Interrupted;
        }
        if !bytes.is_empty() || code == 2 {
            return Output::Json(code, bytes);
        }
    }
    if interrupted {
        Output::Interrupted
    } else {
        Output::Unavailable
    }
}

async fn drain(mut pipe: impl AsyncRead + Unpin, limit: usize) -> std::io::Result<Option<Vec<u8>>> {
    let mut bytes = Some(Vec::new());
    let mut chunk = [0u8; 8192];
    loop {
        let read = pipe.read(&mut chunk).await?;
        if read == 0 {
            return Ok(bytes);
        }
        if let Some(buffer) = bytes.as_mut() {
            if buffer.len() + read > limit {
                bytes = None;
            } else {
                buffer.extend_from_slice(&chunk[..read]);
            }
        }
    }
}

fn signal(pid: libc::pid_t, value: libc::c_int) {
    // SAFETY: kill does not dereference memory. PIDs come from our live child tree.
    unsafe { libc::kill(pid, value) };
}

fn terminate_tree(pid: libc::pid_t) -> Vec<libc::pid_t> {
    // Freeze the Python host before enumerating its workers so no new ripgrep
    // session can be started after the enumeration. Each worker has its own PGID.
    signal(pid, libc::SIGSTOP);
    let mut workers = Vec::new();
    terminate_children(pid, &mut workers);
    workers
}

fn terminate_children(parent: libc::pid_t, workers: &mut Vec<libc::pid_t>) {
    let mut pids = [0 as libc::pid_t; 256];
    // SAFETY: the buffer is writable for the byte size given to libproc.
    unsafe {
        libc::proc_listchildpids(
            parent,
            pids.as_mut_ptr().cast(),
            std::mem::size_of_val(&pids) as _,
        )
    };
    for pid in pids.into_iter().filter(|pid| *pid > 0) {
        signal(pid, libc::SIGSTOP);
        terminate_children(pid, workers);
        // SAFETY: getpgid just looks up the group of this direct descendant.
        let group = unsafe { libc::getpgid(pid) };
        signal(if group == pid { -pid } else { pid }, libc::SIGKILL);
        workers.push(pid);
    }
}

async fn wait_workers(workers: &[libc::pid_t]) {
    // SAFETY: signal 0 queries process existence without delivering a signal.
    while workers
        .iter()
        .any(|&pid| unsafe { libc::kill(pid, 0) } == 0)
    {
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
}

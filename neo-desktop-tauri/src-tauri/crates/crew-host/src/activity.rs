use super::{persist, Event, Failure, State};
use regex::Regex;
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::Path;
use std::sync::LazyLock;
use std::time::{Duration, Instant};
use uuid::Uuid;

const MAX_EVENTS: usize = 160;
const MAX_SOURCE_BYTES: usize = 16_384;
const FLUSH_INTERVAL: Duration = Duration::from_millis(350);

static ESCAPES: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))").unwrap()
});
static SECRETS: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(concat!(
        r"(?is)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\z)",
        r"|\b(?:bearer|basic)\s+[^\s,;]+",
        r#"|\b(?:[\w.-]*(?:password|passwd|secret|token|api[_-]?key|_key|_pwd|_dsn)|authorization|(?:set-)?cookie)["']?\s*[:=]\s*(?:"[^"\r\n]*"?|'[^'\r\n]*'?|[^\s,;}]+)"#,
        r"|\b[a-z][a-z0-9+.-]*://[^\s/@:]+:[^\s/@]+@",
        r"|\b(?:gh[posru]_[a-z0-9]{16,}|github_pat_[a-z0-9_]{18,}|sk-[a-z0-9_-]{16,}|xox[baprs]-[a-z0-9-]{10,}|AKIA[A-Z0-9]{16}|eyJ[a-z0-9_-]+\.[a-z0-9_-]+\.[a-z0-9_-]+)\b",
    )).unwrap()
});

pub(super) fn visible(text: &str, limit: usize) -> String {
    let text = ESCAPES.replace_all(text, "");
    let text: String = text
        .chars()
        .filter(|c| !c.is_control() || matches!(c, '\n' | '\t'))
        .collect();
    SECRETS
        .replace_all(&text, "«oculto»")
        .trim()
        .chars()
        .take(limit)
        .collect()
}

#[derive(Default)]
struct Buffer {
    text: String,
    clipped: bool,
}

impl Buffer {
    fn append(&mut self, text: &str) {
        if self.clipped {
            return;
        }
        let available = MAX_SOURCE_BYTES - self.text.len();
        self.clipped = available < text.len();
        let mut end = available.min(text.len());
        while !text.is_char_boundary(end) {
            end -= 1;
        }
        self.text.push_str(&text[..end]);
    }

    fn preview(&self, complete: bool, limit: usize) -> String {
        // A token or a control sequence may span several ACP fragments.
        let text = if complete && !self.clipped {
            self.text.as_str()
        } else {
            self.text.rsplit_once('\n').map_or("", |(lines, _)| lines)
        };
        visible(text, limit)
    }

    fn prose(&self, complete: bool) -> String {
        let text = if complete && !self.clipped {
            self.text.as_str()
        } else {
            self.text.rsplit_once(char::is_whitespace).map_or("", |(words, _)| words)
        };
        visible(text, 1200)
    }
}

struct Progress {
    id: Uuid,
    key: String,
    kind: &'static str,
    text: Buffer,
    published: String,
    complete: bool,
    dirty: bool,
}

struct Tool {
    id: Uuid,
    command: bool,
    output: Buffer,
    published: String,
    complete: bool,
    dirty: bool,
}

pub(super) struct Journal<'a> {
    path: &'a Path,
    state: &'a mut State,
    pending: Vec<(&'static str, Value)>,
    tools: HashMap<String, Tool>,
    progress: Vec<Progress>,
    commentary: Buffer,
    last_plan: String,
    last_flush: Instant,
}

impl<'a> Journal<'a> {
    pub(super) fn new(path: &'a Path, state: &'a mut State) -> Self {
        Self {
            path,
            state,
            pending: Vec::new(),
            tools: HashMap::new(),
            progress: Vec::new(),
            commentary: Buffer::default(),
            last_plan: String::new(),
            last_flush: Instant::now(),
        }
    }

    pub(super) fn observe(&mut self, update: &Value, prefix: Option<&str>, phase: Option<&str>) {
        if self.state.events.len() + self.pending.len() >= MAX_EVENTS {
            return;
        }
        match update["sessionUpdate"].as_str() {
            Some("agent_message_chunk") => {
                if let Some(text) = update["content"]["text"].as_str() {
                    match phase {
                        Some("commentary") => self.observe_progress(update, "commentary", text, false),
                        Some("final_answer") => self.publish_progress(true),
                        _ => self.commentary.append(text),
                    }
                }
            }
            Some("agent_thought_chunk") => {
                // ACP uses this same variant for the raw trace. Only the native
                // proxy can mark text from the provider's summary field.
                if let Some(summary) = prefix.and_then(|prefix| update["content"]["text"].as_str()?.strip_prefix(prefix)) {
                    if let Some(text) = summary.strip_prefix('=') {
                        self.observe_progress(update, "summary", text, true);
                    } else if let Some(text) = summary.strip_prefix('+') {
                        self.observe_progress(update, "summary", text, false);
                    }
                }
            }
            Some("plan") => {
                let step = update["entries"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .find(|step| step["status"] == "in_progress")
                    .and_then(|step| step["content"].as_str())
                    .unwrap_or_default();
                let step = visible(step, 360);
                if !step.is_empty() && step != self.last_plan {
                    self.publish_progress(true);
                    self.pending.push(("answer", json!({"text":step})));
                    self.last_plan = step;
                }
            }
            Some("tool_call" | "tool_call_update") => self.observe_tool(update, prefix),
            _ => {}
        }
    }

    fn observe_progress(&mut self, update: &Value, kind: &'static str, text: &str, snapshot: bool) {
        let Some(key) = update["messageId"].as_str().filter(|id| id.len() <= 256) else {
            return;
        };
        let index = match self.progress.iter().position(|row| row.key == key && row.kind == kind) {
            Some(index) => index,
            None if self.progress.len() < MAX_EVENTS => {
                self.publish_progress(true);
                self.progress.push(Progress {
                    id: Uuid::new_v4(),
                    key: key.to_owned(),
                    kind,
                    text: Buffer::default(),
                    published: String::new(),
                    complete: false,
                    dirty: false,
                });
                self.progress.len() - 1
            }
            None => return,
        };
        let row = &mut self.progress[index];
        if snapshot {
            row.text = Buffer::default();
        }
        row.text.append(text);
        row.complete = false;
        row.dirty = true;
        if snapshot {
            self.publish_progress(true);
        }
    }

    fn publish_progress(&mut self, complete: bool) {
        for row in self.progress.iter_mut().filter(|row| row.dirty || (complete && !row.complete)) {
            let text = row.text.prose(complete);
            if !text.is_empty() && text != row.published {
                row.published = text;
                self.pending.push(("answer", json!({"id":row.id,"kind":row.kind,"text":row.published})));
            }
            row.complete = complete;
            row.dirty = false;
        }
    }

    fn observe_tool(&mut self, update: &Value, output_prefix: Option<&str>) {
        let Some(key) = update["toolCallId"].as_str().filter(|key| key.len() <= 256) else {
            return;
        };
        let is_start = update["sessionUpdate"] == "tool_call";
        let is_mcp = update["_meta"]["is_mcp_tool_call"] == true;
        let integration = update["rawInput"]["server"].as_str().filter(|server| {
            is_mcp && !server.is_empty() && server.len() <= 80
                && server.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_'))
        });
        let kind = update["kind"].as_str().filter(|kind| {
            matches!(
                *kind,
                "read"
                    | "edit"
                    | "delete"
                    | "move"
                    | "search"
                    | "execute"
                    | "fetch"
                    | "think"
                    | "switch_mode"
            )
        });
        let status = update["status"].as_str().filter(|status| {
            matches!(
                *status,
                "pending" | "in_progress" | "completed" | "failed" | "cancelled"
            )
        });
        if is_start && !self.tools.contains_key(key) {
            self.publish_progress(true);
            let text = std::mem::take(&mut self.commentary).preview(true, 360);
            if !text.is_empty() {
                self.pending.push(("answer", json!({"text":text})));
            }
            self.tools.insert(
                key.to_owned(),
                Tool {
                    id: Uuid::new_v4(),
                    command: kind == Some("execute") && !is_mcp,
                    output: Buffer::default(),
                    published: String::new(),
                    complete: false,
                    dirty: false,
                },
            );
        }
        let Some(tool) = self.tools.get_mut(key) else {
            return;
        };
        tool.command |= kind == Some("execute") && !is_mcp;
        let id = tool.id;
        let title = update["title"].as_str().map(|title| visible(title, 200));
        if is_start || kind.is_some() || status.is_some() || title.is_some() {
            self.pending.push((
                "tool_call",
                json!({"id":id,"kind":kind,"status":status,"title":title,"integration":integration}),
            ));
        }
        if !tool.command {
            return;
        }
        let meta = &update["_meta"];
        if let Some(delta) = meta["terminal_output_delta"]["data"].as_str() {
            if let Some(snapshot) = output_prefix.and_then(|prefix| delta.strip_prefix(prefix)) {
                tool.output = Buffer::default();
                tool.output.append(snapshot);
            } else {
                tool.output.append(delta);
            }
            tool.dirty = true;
        } else if let Some(text) = meta["terminal_output"]["data"].as_str() {
            tool.output = Buffer::default();
            tool.output.append(text);
            tool.dirty = true;
        } else if matches!(status, Some("completed" | "failed")) && tool.output.text.is_empty() {
            for item in update["content"].as_array().into_iter().flatten() {
                if item["type"] == "content" && item["content"]["type"] == "text" {
                    if let Some(text) = item["content"]["text"].as_str() {
                        tool.output.append(text);
                        tool.output.append("\n");
                        tool.dirty = true;
                    }
                }
            }
        }
        if matches!(status, Some("completed" | "failed" | "cancelled")) {
            tool.complete = true;
            tool.dirty = true;
        }
    }

    pub(super) fn flush(&mut self, final_flush: bool) -> Result<(), Failure> {
        if !final_flush && self.last_flush.elapsed() < FLUSH_INTERVAL {
            return Ok(());
        }
        self.last_flush = Instant::now();
        self.publish_progress(final_flush);
        for tool in self
            .tools
            .values_mut()
            .filter(|tool| tool.dirty || final_flush)
        {
            let output = tool.output.preview(tool.complete, 1600);
            if output != tool.published {
                tool.published = output;
                self.pending
                    .push(("tool_call", json!({"id":tool.id,"output":tool.published})));
            }
            tool.dirty = false;
        }
        let available = MAX_EVENTS.saturating_sub(self.state.events.len());
        if self.pending.is_empty() || available == 0 {
            self.pending.clear();
            return Ok(());
        }
        if self.pending.len() >= available {
            self.pending.truncate(available - 1);
            self.pending.push((
                "answer",
                json!({"text":"O histórico atingiu o limite de atividade desta tentativa."}),
            ));
        }
        let at = chrono::Utc::now().to_rfc3339();
        for (kind, payload) in self.pending.drain(..) {
            self.state.events.push(Event {
                seq: self.state.events.len() + 1,
                kind: kind.to_owned(),
                at: Some(at.clone()),
                payload,
            });
        }
        persist(self.path, self.state).map_err(Failure::Transport)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn persists_only_public_progress_and_redacted_command_output_across_fragments() {
        let path = std::env::temp_dir().join(format!("crew-activity-{}", Uuid::new_v4()));
        super::super::create_dir(&path).unwrap();
        let mut state = State {
            fingerprint: "fixture".into(),
            status: "running".into(),
            events: vec![],
            result: None,
        };
        let mut journal = Journal::new(&path, &mut state);
        for update in [
            json!({"sessionUpdate":"agent_thought_chunk","content":{"text":"private trace"}}),
            json!({"sessionUpdate":"agent_message_chunk","content":{"text":"Vou executar os testes."}}),
            json!({"sessionUpdate":"tool_call","toolCallId":"test","kind":"execute",
                   "title":"pytest","status":"in_progress","rawInput":{"ignore":"private input"}}),
            json!({"sessionUpdate":"tool_call_update","toolCallId":"test",
                   "_meta":{"terminal_output_delta":{"data":"test_a PASSED\nTEST_TOKEN=split"}}}),
        ] {
            journal.observe(&update, None, None);
        }
        assert!(journal.flush(true).is_ok());
        assert_eq!(journal.state.events[2].payload["output"], "test_a PASSED");
        for update in [
            json!({"sessionUpdate":"tool_call_update","toolCallId":"test",
                   "_meta":{"terminal_output_delta":{"data":"-value\ntest_b PASSED"}}}),
            json!({"sessionUpdate":"tool_call_update","toolCallId":"test","status":"completed",
                   "rawOutput":{"ignore":"private output"}}),
            json!({"sessionUpdate":"agent_message_chunk","content":{"text":"Resposta final."}}),
        ] {
            journal.observe(&update, None, None);
        }
        assert!(journal.flush(true).is_ok());
        let events = &journal.state.events;
        assert_eq!(events[0].payload["text"], "Vou executar os testes.");
        assert_eq!(events[3].payload["status"], "completed");
        assert_eq!(events[1].payload["id"], events[4].payload["id"]);
        assert_eq!(
            events[4].payload["output"],
            "test_a PASSED\n«oculto»\ntest_b PASSED"
        );
        let wire = serde_json::to_string(events).unwrap();
        for omitted in ["private", "split-value", "Resposta final."] {
            assert!(!wire.contains(omitted));
        }
        assert!(events
            .iter()
            .enumerate()
            .all(|(index, event)| event.seq == index + 1));
        std::fs::remove_dir_all(path).unwrap();
    }

    #[test]
    fn publishes_native_comments_and_summaries_without_a_tool_call() {
        let path = std::env::temp_dir().join(format!("crew-activity-{}", Uuid::new_v4()));
        super::super::create_dir(&path).unwrap();
        let mut state = State {
            fingerprint: "fixture".into(),
            status: "running".into(),
            events: vec![],
            result: None,
        };
        let mut journal = Journal::new(&path, &mut state);
        let comment = |id, text| json!({
            "sessionUpdate":"agent_message_chunk", "messageId":id, "content":{"text":text},
        });
        let thought = |id, text| json!({
            "sessionUpdate":"agent_thought_chunk", "messageId":id, "content":{"text":text},
        });
        let prefix = Some("neo-output:fixture\n");
        journal.observe(&comment("1", "Conferindo a fonte"), prefix, Some("commentary"));
        journal.last_flush -= FLUSH_INTERVAL;
        assert!(journal.flush(false).is_ok());
        assert_eq!(journal.state.events[0].payload["text"], "Conferindo a");

        journal.observe(&comment("1", " original."), prefix, Some("commentary"));
        journal.observe(&thought("2", "private reasoning"), prefix, None);
        journal.observe(&thought("2", "neo-output:fixture\n+Comparando os"), prefix, None);
        journal.observe(&thought("2", "neo-output:fixture\n=Comparando os resultados."), prefix, None);
        journal.observe(&comment("3", "A fonte está correta."), prefix, Some("commentary"));
        journal.observe(&comment("4", "Entrega final"), prefix, Some("final_answer"));
        assert!(journal.flush(true).is_ok());
        let events = &journal.state.events;
        assert_eq!(events.len(), 4);
        assert_eq!(events[0].payload["id"], events[1].payload["id"]);
        assert_eq!(events[1].payload["text"], "Conferindo a fonte original.");
        assert_eq!(events[2].payload["kind"], "summary");
        assert_eq!(events[2].payload["text"], "Comparando os resultados.");
        assert_eq!(events[3].payload["text"], "A fonte está correta.");
        std::fs::remove_dir_all(path).unwrap();
    }

    #[test]
    fn replaces_incomplete_codex_deltas_with_the_completed_snapshot() {
        let path = std::env::temp_dir().join(format!("crew-activity-{}", Uuid::new_v4()));
        super::super::create_dir(&path).unwrap();
        let mut state = State {
            fingerprint: "fixture".into(),
            status: "running".into(),
            events: vec![],
            result: None,
        };
        let mut journal = Journal::new(&path, &mut state);
        let prefix = Some("neo-output:fixture\n");
        journal.observe(
            &json!({"sessionUpdate":"tool_call","toolCallId":"cmd","kind":"execute","status":"in_progress"}),
            prefix,
            None,
        );
        journal.observe(
            &json!({"sessionUpdate":"tool_call_update","toolCallId":"cmd",
                   "_meta":{"terminal_output_delta":{"data":"SEGUNDO\n"}}}),
            prefix,
            None,
        );
        assert!(journal.flush(true).is_ok());
        assert_eq!(journal.state.events[1].payload["output"], "SEGUNDO");
        journal.observe(
            &json!({"sessionUpdate":"tool_call_update","toolCallId":"cmd",
                   "_meta":{"terminal_output_delta":{"data":"neo-output:fixture\nPRIMEIRO\nSEGUNDO\nTERCEIRO"}}}),
            prefix,
            None,
        );
        journal.observe(
            &json!({"sessionUpdate":"tool_call_update","toolCallId":"cmd","status":"completed"}),
            prefix,
            None,
        );
        assert!(journal.flush(true).is_ok());
        assert_eq!(
            journal.state.events[3].payload["output"],
            "PRIMEIRO\nSEGUNDO\nTERCEIRO"
        );
        assert_eq!(
            journal.state.events[3].payload["id"],
            journal.state.events[1].payload["id"]
        );
        std::fs::remove_dir_all(path).unwrap();
    }
}

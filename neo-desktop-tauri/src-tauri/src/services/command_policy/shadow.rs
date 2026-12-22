//! Parser Bash (tree-sitter) da política de comandos — o ÚNICO leitor de sintaxe.
//! Classifica sem executar o shell e entrega os argumentos à política de verbos e caminhos.
//! Entende pipeline, `&&`/`||`/`;`, stderr para /dev/null, `$HOME`, `cd` na frente,
//! `for … in …; do …; done`, `while [IFS=] read -r x; do …; done [< arquivo]`,
//! `if`/`elif`/`else` com `[ ]`, `[[ ]]` e comando como condição, e `$(…)`.
//! O resto pede permissão.

use std::path::{Component, Path, PathBuf};
use tree_sitter::{Node, Parser};

use super::{eval_segment, read_ok, resolve_arg, Tok, Verdict, MAX_SEGMENTS};

type Parsed<T> = Result<T, &'static str>;

#[derive(Clone, Copy, PartialEq, Eq)]
enum Link {
    And,
    Or,
    Pipe,
    Sequence,
}

#[derive(Default)]
struct Segment {
    args: Vec<Tok>,
    next: Option<Link>,
}

pub(super) fn evaluate(command: &str, cwd: &Path) -> Verdict {
    let home = std::env::var("HOME").ok();
    match parse(command, home.as_deref()) {
        Ok(segments) => check_segments(&segments, cwd),
        Err(reason) => Verdict::Ask(reason.into()),
    }
}

fn parse(source: &str, home: Option<&str>) -> Parsed<Vec<Segment>> {
    // A gramática e o Bash divergem em alguns espaços e continuações de linha.
    if source.len() > usize::from(u16::MAX) {
        return Err("comando longo demais para o parser");
    }
    if source.contains("\\\n")
        || source
            .chars()
            .any(|c| !matches!(c, ' ' | '\t' | '\n') && (c.is_whitespace() || c.is_control()))
    {
        return Err("espaço, controle ou continuação de linha fora da política");
    }

    let mut parser = Parser::new();
    parser
        .set_language(&tree_sitter_bash::LANGUAGE.into())
        .map_err(|_| "gramática Bash indisponível")?;
    let tree = parser
        .parse(source, None)
        .ok_or("parser Bash indisponível")?;
    let root = tree.root_node();
    if root.has_error() {
        return Err("erro de sintaxe Bash");
    }
    let mut walker = Walker {
        source,
        home,
        vars: Vec::new(),
        nested: 0,
        segments: Vec::new(),
        stdin_file: None,
    };
    walker.block(root, 0)?;
    if walker.segments.is_empty() {
        return Err("comando vazio");
    }
    Ok(walker.segments)
}

/// Percorre o AST e junta os segmentos na ordem em que o shell os roda.
///
/// * `for x in a b; do …; done` vira o corpo repetido uma vez por valor, com `$x`
///   trocado pelo valor (`vars`). Valor com curinga continua curinga: `cat "$f"`
///   numa volta sobre `*.txt` é conferido como `cat *.txt`, arquivo por arquivo.
/// * `$(…)`: os comandos de dentro entram ANTES do comando de fora (rodam antes) e
///   passam pela mesma política. O texto que devolvem só se sabe rodando, então o
///   argumento fica opaco, e só `echo`/`printf` aceitam argumento opaco.
struct Walker<'s> {
    source: &'s str,
    home: Option<&'s str>,
    vars: Vec<(&'s str, Tok)>,
    /// Dentro de `for` ou de `$(…)`: aí um `cd` não é o `cd` que abre o comando.
    nested: usize,
    segments: Vec<Segment>,
    /// `< arquivo` do comando que está sendo lido (já conferido): o `while read`
    /// dele usa o conteúdo para saber os valores da variável.
    stdin_file: Option<PathBuf>,
}

impl<'s> Walker<'s> {
    fn connect(&mut self, link: Link) -> Parsed<()> {
        let last = self.segments.last_mut().ok_or("separador sem comando")?;
        if last.next.is_some() {
            return Err("separadores sem comando entre eles");
        }
        last.next = Some(link);
        Ok(())
    }

    /// O segmento anterior ainda sem ligação (um `$(…)` ou a volta anterior de um
    /// `for`) roda antes do que vem agora, em sequência.
    fn sequence_after_pending(&mut self) -> Parsed<()> {
        if self.segments.last().is_some_and(|last| last.next.is_none()) {
            self.connect(Link::Sequence)?;
        }
        Ok(())
    }

    /// Lista de comandos: o programa inteiro, o corpo de um `for` ou o de um `$(…)`.
    fn block(&mut self, node: Node<'_>, depth: usize) -> Parsed<()> {
        // O `;` só liga quando vem outro comando depois: o `;` final de `do …; done`
        // não pode ocupar a ligação que o `| head` de fora vai usar.
        let mut previous_end: Option<usize> = None;
        let mut separated = false;
        let mut cursor = node.walk();
        for child in node.children(&mut cursor) {
            match child.kind() {
                "comment" | "do" | "done" | "$(" | ")" | "if" | "then" | "fi" | "elif" | "else"
                | "while" => {}
                ";" => {
                    if separated || previous_end.is_none() {
                        return Err("separadores sem comando entre eles");
                    }
                    separated = true;
                }
                _ => {
                    if self.segments.last().is_some_and(|last| last.next.is_none()) {
                        if let Some(end) = previous_end {
                            let clause = matches!(child.kind(), "elif_clause" | "else_clause");
                            if !separated && !clause && !self.source[end..child.start_byte()].contains('\n') {
                                return Err("comandos sem separador");
                            }
                        }
                        self.connect(Link::Sequence)?;
                    }
                    separated = false;
                    self.statement(child, depth)?;
                    previous_end = Some(child.end_byte());
                }
            }
        }
        Ok(())
    }

    fn statement(&mut self, node: Node<'_>, depth: usize) -> Parsed<()> {
        if depth >= MAX_SEGMENTS * 3 || self.segments.len() >= MAX_SEGMENTS {
            return Err("comandos encadeados demais");
        }
        let mut cursor = node.walk();
        match node.kind() {
            "command" => {
                let mut segment = Segment::default();
                for child in node.children(&mut cursor) {
                    match child.kind() {
                        "comment" => {}
                        "file_redirect" => {
                            let had_program = !segment.args.is_empty();
                            let extra = self.redirect(child, depth)?;
                            segment.args.extend(extra);
                            if !had_program && !segment.args.is_empty() {
                                return Err("argumentos antes do programa");
                            }
                        }
                        "command_name" if segment.args.is_empty() => {
                            let tok = self.word(child, depth)?;
                            segment.args.push(tok);
                        }
                        _ if !segment.args.is_empty() => {
                            let tok = self.word(child, depth)?;
                            segment.args.push(tok);
                        }
                        _ => return Err("construção antes do programa fora da política"),
                    }
                }
                let Some(program) = segment.args.first() else {
                    return Err("programa vazio");
                };
                if program.glob || program.opaque || program.text.is_empty() {
                    return Err("programa vazio, com curinga ou vindo de `$(…)`");
                }
                if self.nested > 0 && program.text == "cd" {
                    return Err("`cd` dentro de `for` ou de `$(…)`");
                }
                self.sequence_after_pending()?;
                self.segments.push(segment);
            }
            "list" | "pipeline" => {
                for child in node.children(&mut cursor) {
                    match child.kind() {
                        "comment" => {}
                        "&&" => self.connect(Link::And)?,
                        "||" => self.connect(Link::Or)?,
                        "|" => self.connect(Link::Pipe)?,
                        _ => self.statement(child, depth + 1)?,
                    }
                }
            }
            "redirected_statement" => {
                let body = node
                    .child_by_field_name("body")
                    .ok_or("redirecionamento sem comando")?;
                let redirects: Vec<_> = node
                    .children(&mut cursor)
                    .filter(|child| *child != body && child.kind() != "comment")
                    .collect();
                // `< arquivo` vale antes do corpo: o `while read` precisa do arquivo.
                let mut stdin = None;
                let mut others = Vec::new();
                for child in redirects {
                    match self.stdin_redirect(child, depth)? {
                        Some(path) if stdin.is_none() => stdin = Some(path),
                        Some(_) => return Err("duas entradas redirecionadas"),
                        None => others.push(child),
                    }
                }
                self.stdin_file = stdin;
                let result = self.statement(body, depth + 1);
                self.stdin_file = None;
                result?;
                let last = self
                    .segments
                    .len()
                    .checked_sub(1)
                    .ok_or("redirecionamento sem comando")?;
                for child in others {
                    {
                        let before = self.segments.len();
                        let extra = self.redirect(child, depth)?;
                        if self.segments.len() != before {
                            return Err("`$(…)` depois de redirecionamento");
                        }
                        self.segments[last].args.extend(extra);
                    }
                }
            }
            "for_statement" => self.for_loop(node, depth)?,
            "while_statement" => self.while_read(node, depth)?,
            "if_statement" => {
                // Todos os ramos são conferidos como se rodassem, na ordem do texto.
                self.nested += 1;
                let result = self.block(node, depth + 1);
                self.nested -= 1;
                result?;
            }
            "elif_clause" | "else_clause" => self.block(node, depth + 1)?,
            "negated_command" => {
                for child in node.children(&mut cursor) {
                    if child.is_named() {
                        self.statement(child, depth + 1)?;
                    }
                }
            }
            "test_command" => self.test_command(node, depth)?,
            _ => return Err("construção de shell fora da política"),
        }
        Ok(())
    }

    fn for_loop(&mut self, node: Node<'_>, depth: usize) -> Parsed<()> {
        // `select` usa o mesmo nó e lê a escolha do teclado.
        if node.child(0).map(|n| n.kind()) != Some("for") {
            return Err("`select` fora da política");
        }
        let var = node
            .child_by_field_name("variable")
            .ok_or("for sem variável")?;
        let name = &self.source[var.byte_range()];
        if !is_name(name) || name == "HOME" {
            return Err("variável do for fora da política");
        }
        let mut values = Vec::new();
        let mut cursor = node.walk();
        let nodes: Vec<_> = node.children_by_field_name("value", &mut cursor).collect();
        for value in nodes {
            let before = self.segments.len();
            let tok = self.word(value, depth + 1)?;
            if tok.opaque || self.segments.len() != before {
                return Err("lista do for que só se sabe rodando");
            }
            values.push(tok);
        }
        if values.is_empty() {
            return Err("for sem lista explícita de valores");
        }
        let body = node
            .child_by_field_name("body")
            .filter(|body| body.kind() == "do_group")
            .ok_or("for sem do … done")?;
        self.nested += 1;
        for value in values {
            self.sequence_after_pending()?;
            self.vars.push((name, value));
            let result = self.block(body, depth + 1);
            self.vars.pop();
            result?;
        }
        self.nested -= 1;
        Ok(())
    }

    /// `< /caminho/absoluto`: a entrada é lida pelo programa, então o arquivo passa
    /// pela mesma conferência de leitura. Caminho relativo pede permissão: o `cd`
    /// que o antecede muda o lugar onde ele cairia.
    fn stdin_redirect(&mut self, node: Node<'_>, depth: usize) -> Parsed<Option<PathBuf>> {
        if node.kind() != "file_redirect" {
            return Ok(None);
        }
        let mut cursor = node.walk();
        let children: Vec<_> = node.children(&mut cursor).collect();
        let [operator, target] = children.as_slice() else {
            return Ok(None);
        };
        if operator.kind() != "<" {
            return Ok(None);
        }
        let tok = self.word(*target, depth)?;
        if tok.glob || tok.opaque || !Path::new(&tok.text).is_absolute() {
            return Err("entrada `<` precisa de um caminho absoluto e sem curinga");
        }
        let path = resolve_arg(Path::new("/"), &tok.text, false);
        read_ok(&path).map_err(|_| "entrada `<` em arquivo sensível ou fora da política")?;
        Ok(Some(path))
    }

    /// `while [IFS=] read -r x; do …; done`. A variável recebe uma linha por volta:
    /// se a entrada é um arquivo conferido e nada antes pode tê-lo reescrito, cada
    /// linha vira um valor, como no `for`; senão a variável é opaca.
    fn while_read(&mut self, node: Node<'_>, depth: usize) -> Parsed<()> {
        const SHAPE: &str = "`while` só entra com `read -r variavel`";
        if node.child(0).map(|n| n.kind()) != Some("while") {
            return Err(SHAPE);
        }
        let condition = node.child_by_field_name("condition").ok_or(SHAPE)?;
        if condition.kind() != "command" {
            return Err(SHAPE);
        }
        let mut cursor = condition.walk();
        let mut trim = true;
        let mut words = Vec::new();
        for child in condition.children(&mut cursor) {
            match child.kind() {
                "variable_assignment" if words.is_empty() => {
                    if &self.source[child.byte_range()] != "IFS=" {
                        return Err(SHAPE);
                    }
                    trim = false;
                }
                "command_name" | "word" => words.push(&self.source[child.byte_range()]),
                _ => return Err(SHAPE),
            }
        }
        let [read, flag, name] = words.as_slice() else {
            return Err(SHAPE);
        };
        if *read != "read" || *flag != "-r" || !is_name(name) || *name == "HOME" {
            return Err(SHAPE);
        }
        let body = node
            .child_by_field_name("body")
            .filter(|body| body.kind() == "do_group")
            .ok_or("while sem do … done")?;

        let writes_before = self.segments.iter().any(|segment| {
            segment
                .args
                .first()
                .is_some_and(|tok| super::WRITE_OK.contains(&tok.text.as_str()))
        });
        let values = match self.stdin_file.take() {
            Some(path) if !writes_before => read_lines(&path, trim),
            _ => None,
        };
        self.nested += 1;
        let result = match values {
            Some(values) => values.into_iter().try_for_each(|value| {
                self.sequence_after_pending()?;
                self.vars.push((name, value));
                let result = self.block(body, depth + 1);
                self.vars.pop();
                result
            }),
            None => {
                self.vars.push((
                    name,
                    Tok {
                        text: String::new(),
                        glob: false,
                        expand_tilde: false,
                        opaque: true,
                    },
                ));
                let result = self.block(body, depth + 1);
                self.vars.pop();
                result
            }
        };
        self.nested -= 1;
        result
    }

    /// `[ … ]` e `[[ … ]]`: só comparam. Os operandos passam por `word` (variáveis,
    /// `$(…)`), mas não são conferidos como caminho: o teste só vê se existe.
    fn test_command(&mut self, node: Node<'_>, depth: usize) -> Parsed<()> {
        fn walk(me: &mut Walker<'_>, node: Node<'_>, depth: usize) -> Parsed<()> {
            let mut cursor = node.walk();
            let children: Vec<_> = node.children(&mut cursor).collect();
            for child in children {
                if !child.is_named() {
                    continue;
                }
                match child.kind() {
                    "test_operator" => {}
                    "unary_expression" | "binary_expression" | "parenthesized_expression"
                    | "negated_expression" => walk(me, child, depth)?,
                    "extglob_pattern" | "regex" => {
                        if me.source[child.byte_range()].contains(['$', '`']) {
                            return Err("expansão dentro de padrão do teste");
                        }
                    }
                    _ => {
                        me.word(child, depth)?;
                    }
                }
            }
            Ok(())
        }
        walk(self, node, depth + 1)?;
        self.sequence_after_pending()?;
        self.segments.push(Segment {
            args: vec![Tok {
                text: "test".into(),
                glob: false,
                expand_tilde: false,
                opaque: false,
            }],
            next: None,
        });
        Ok(())
    }

    fn substitution(&mut self, node: Node<'_>, depth: usize) -> Parsed<()> {
        if !self.source[node.byte_range()].starts_with("$(") {
            return Err("substituição de comando com crase");
        }
        self.sequence_after_pending()?;
        let before = self.segments.len();
        self.nested += 1;
        self.block(node, depth + 1)?;
        self.nested -= 1;
        if self.segments.len() == before {
            return Err("`$(…)` vazio");
        }
        Ok(())
    }

    /// Todos os `$(…)` de uma palavra (sem descer neles: o `block` de cada um cuida
    /// dos de dentro). Devolve o trecho de cada um no texto do comando.
    fn substitutions(&mut self, node: Node<'_>, depth: usize, out: &mut Vec<(usize, usize)>) -> Parsed<()> {
        match node.kind() {
            "command_substitution" => {
                self.substitution(node, depth)?;
                out.push((node.start_byte(), node.end_byte()));
            }
            "process_substitution" | "arithmetic_expansion" => {
                return Err("expansão fora da política");
            }
            _ => {
                let mut cursor = node.walk();
                let children: Vec<_> = node.children(&mut cursor).collect();
                for child in children {
                    self.substitutions(child, depth, out)?;
                }
            }
        }
        Ok(())
    }

    fn word(&mut self, node: Node<'_>, depth: usize) -> Parsed<Tok> {
        if !matches!(
            node.kind(),
            "command_name"
                | "word"
                | "number"
                | "raw_string"
                | "string"
                | "concatenation"
                | "simple_expansion"
                | "expansion"
                | "command_substitution"
        ) {
            return Err("palavra com sintaxe ou expansão fora da política");
        }
        let mut subs = Vec::new();
        self.substitutions(node, depth + 1, &mut subs)?;
        decode_word(
            &self.source[node.byte_range()],
            node.start_byte(),
            &subs,
            self.home,
            &self.vars,
        )
    }

    fn redirect(&mut self, node: Node<'_>, depth: usize) -> Parsed<Vec<Tok>> {
        const UNSUPPORTED: &str = "só stderr para /dev/null ou 2>&1 entra na política";
        if node.kind() != "file_redirect" {
            return Err(UNSUPPORTED);
        }
        let mut cursor = node.walk();
        let children: Vec<_> = node.children(&mut cursor).collect();
        let [fd, operator, target, rest @ ..] = children.as_slice() else {
            return Err(UNSUPPORTED);
        };
        if fd.kind() != "file_descriptor"
            || &self.source[fd.byte_range()] != "2"
            || fd.end_byte() != operator.start_byte()
        {
            return Err(UNSUPPORTED);
        }
        // O alvo estático deve continuar sendo o mesmo durante a execução.
        let target_text = &self.source[target.byte_range()];
        if !matches!(
            (operator.kind(), target_text),
            (">", "/dev/null" | "'/dev/null'" | "\"/dev/null\"") | (">&", "1")
        ) {
            return Err(UNSUPPORTED);
        }
        // A gramática põe argumentos após o redirecionamento dentro de file_redirect.
        let mut args = Vec::new();
        for child in rest {
            if child.kind() != "comment" {
                args.push(self.word(*child, depth)?);
            }
        }
        Ok(args)
    }
}

/// Linhas do arquivo como valores de `read -r`. Arquivo grande demais, ilegível
/// ou com mais de 200 linhas vira `None` (variável opaca).
fn read_lines(path: &Path, trim: bool) -> Option<Vec<Tok>> {
    const MAX_BYTES: u64 = 64 * 1024;
    const MAX_LINES: usize = 200;
    if std::fs::metadata(path).ok()?.len() > MAX_BYTES {
        return None;
    }
    let text = std::fs::read_to_string(path).ok()?;
    let lines: Vec<&str> = text.split('\n').collect();
    // Texto terminado em quebra de linha deixa uma sobra vazia no fim do split.
    let lines = match lines.split_last() {
        Some((last, rest)) if last.is_empty() => rest,
        _ => &lines[..],
    };
    if lines.len() > MAX_LINES {
        return None;
    }
    Some(
        lines
            .iter()
            .map(|line| Tok {
                text: if trim {
                    line.trim_matches([' ', '\t']).to_string()
                } else {
                    line.to_string()
                },
                glob: false,
                expand_tilde: false,
                opaque: false,
            })
            .collect(),
    )
}

fn is_name(name: &str) -> bool {
    !name.is_empty()
        && !name.starts_with(|c: char| c.is_ascii_digit())
        && name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
}

#[derive(PartialEq, Eq)]
enum Quote {
    None,
    Single,
    Double,
}

/// O AST delimita cada palavra. A remoção de aspas e barras preserva os bytes que
/// o Bash entregaria ao programa. Expansões aceitas: `$HOME`, as variáveis de `for`
/// em vigor (`vars`) e os `$(…)` já conferidos (`subs`, trechos absolutos no texto,
/// a partir de `base`), que deixam a palavra opaca.
fn decode_word(
    raw: &str,
    base: usize,
    subs: &[(usize, usize)],
    home: Option<&str>,
    vars: &[(&str, Tok)],
) -> Parsed<Tok> {
    let mut chars = raw.chars();
    let mut text = String::new();
    let mut glob = false;
    let mut literal_glob = false;
    let mut opaque = false;
    // Variável de `for` com curinga: só vale sozinha e entre aspas (`"$f"`).
    let mut glob_var: Option<&str> = None;
    let mut glob_var_uses = 0;
    let mut quote = Quote::None;

    if raw == "~" || raw.starts_with("~/") {
        text.push_str(home_value(home)?);
        literal_glob = text.contains(['*', '?', '[']);
        chars.next();
    } else if raw.starts_with(['~', '#']) {
        return Err("tilde ou comentário fora da política");
    }

    while let Some(c) = chars.next() {
        match (&quote, c) {
            (Quote::Single, '\'') | (Quote::Double, '"') => quote = Quote::None,
            (Quote::None, '\'') => quote = Quote::Single,
            (Quote::None, '"') => quote = Quote::Double,
            (Quote::None | Quote::Double, '\\') => {
                let next = chars.next().ok_or("barra invertida sem caractere")?;
                if quote == Quote::Double && !matches!(next, '$' | '`' | '"' | '\\') {
                    text.push('\\');
                }
                literal_glob |= matches!(next, '*' | '?' | '[');
                text.push(next);
            }
            (Quote::None | Quote::Double, '$') => {
                let at = base + raw.len() - chars.as_str().len() - 1;
                if let Some(&(_, end)) = subs.iter().find(|(start, _)| *start == at) {
                    opaque = true;
                    chars = raw[end - base..].chars();
                    continue;
                }
                let tail = chars.as_str();
                // `"…$"` e `…$` no fim: o Bash entrega o `$` literal (âncora de regex).
                if tail.is_empty() || (quote == Quote::Double && tail.starts_with('"')) {
                    text.push('$');
                    continue;
                }
                let (name, rest) = match tail.strip_prefix('{') {
                    Some(inner) => {
                        let close = inner.find('}').ok_or("variável sem fechar")?;
                        (&inner[..close], &inner[close + 1..])
                    }
                    None => {
                        let len = tail
                            .find(|c: char| !(c.is_ascii_alphanumeric() || c == '_'))
                            .unwrap_or(tail.len());
                        (&tail[..len], &tail[len..])
                    }
                };
                if !is_name(name) {
                    return Err("variável ou substituição fora da política");
                }
                if name == "HOME" {
                    let value = home_value(home)?;
                    if quote == Quote::None && value.contains([' ', '\t', '\n', '*', '?', '[']) {
                        return Err("HOME sem aspas pode mudar a quantidade de argumentos");
                    }
                    text.push_str(value);
                    literal_glob |= value.contains(['*', '?', '[']);
                } else if let Some((_, value)) = vars.iter().rev().find(|(n, _)| *n == name) {
                    if value.opaque {
                        opaque = true;
                    } else if value.glob {
                        // Sem aspas, o nome do arquivo casado ainda passa por divisão
                        // de palavras: só se sabe rodando.
                        opaque |= quote == Quote::None;
                        glob_var = Some(value.text.as_str());
                        glob_var_uses += 1;
                    } else if quote == Quote::None
                        && value.text.contains([' ', '\t', '\n', '*', '?', '['])
                    {
                        opaque = true;
                    } else {
                        literal_glob |= value.text.contains(['*', '?', '[']);
                    }
                    text.push_str(&value.text);
                } else {
                    return Err("variável fora da política");
                }
                chars = rest.chars();
            }
            (Quote::None | Quote::Double, '`') => return Err("substituição de comando"),
            (Quote::None, '*' | '?') => {
                glob = true;
                text.push(c);
            }
            (
                Quote::None,
                ' ' | '\t' | '\n' | '{' | '}' | '[' | ']' | '(' | ')' | '<' | '>' | '|' | '&' | ';',
            ) => return Err("metacaractere fora da política"),
            _ => {
                literal_glob |= matches!(c, '*' | '?' | '[');
                text.push(c);
            }
        }
    }

    if quote != Quote::None || (glob && literal_glob) {
        return Err("aspas soltas ou mistura de curingas e caracteres literais");
    }
    if let Some(pattern) = glob_var {
        if glob_var_uses == 1 && !glob && !opaque && text == pattern {
            glob = true;
        } else {
            opaque = true;
        }
    }
    Ok(Tok {
        text,
        glob,
        expand_tilde: false,
        opaque,
    })
}

fn home_value(home: Option<&str>) -> Parsed<&str> {
    home.filter(|value| Path::new(value).is_absolute())
        .ok_or("HOME ausente ou não absoluto")
}

fn check_segments(segments: &[Segment], cwd: &Path) -> Verdict {
    let mut reasons = Vec::new();
    let mut remaining = segments;
    let mut new_cwd = None;
    let mut check_original_cwd = false;
    if let [first, rest @ ..] = segments {
        if first.args[0].text == "cd" {
            if rest.is_empty() || !matches!(first.next, Some(Link::And | Link::Sequence)) {
                return Verdict::Ask("cd precisa abrir uma sequência de comandos".into());
            }
            match cd_target(&first.args[1..], cwd) {
                Ok(path) => new_cwd = Some(path),
                Err(reason) => return Verdict::Ask(reason),
            }
            // O cd pode falhar. Só uma cadeia protegida inteiramente por && (ou
            // um pipeline nessa cadeia) garante que os próximos comandos esperam o cd.
            check_original_cwd = segments[..segments.len() - 1]
                .iter()
                .any(|part| matches!(part.next, Some(Link::Or | Link::Sequence)));
            reasons.push("cd para pasta conferida".into());
            remaining = rest;
        }
    }
    let effective = new_cwd.as_deref().unwrap_or(cwd);
    for segment in remaining {
        match eval_segment(&segment.args, effective) {
            Verdict::Auto(reason) => {
                if !reasons.contains(&reason) {
                    reasons.push(reason);
                }
            }
            ask => return ask,
        }
        if check_original_cwd {
            if let ask @ Verdict::Ask(_) = eval_segment(&segment.args, cwd) {
                return ask;
            }
        }
    }
    Verdict::Auto(reasons.join("; "))
}

pub(super) fn cd_target(args: &[Tok], cwd: &Path) -> Result<std::path::PathBuf, String> {
    let [arg] = args else {
        return Err("cd precisa de uma pasta explícita".into());
    };
    let path = Path::new(&arg.text);
    if arg.glob
        || arg.opaque
        || arg.text.is_empty()
        || arg.text.starts_with('-')
        || path.components().any(|part| part == Component::ParentDir)
        || (!path.is_absolute()
            && !arg.text.starts_with("./")
            && arg.text != "."
            && std::env::var_os("CDPATH").is_some_and(|value| !value.is_empty()))
    {
        return Err("a pasta do cd depende do estado do shell".into());
    }
    let target = resolve_arg(cwd, &arg.text, false);
    if !target.is_dir() {
        return Err("a pasta do cd não existe".into());
    }
    read_ok(&target)?;
    Ok(target)
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use crate::services::command_policy::temp_root;

    #[test]
    fn sombras_de_comandos_do_desktop() {
        let cases = [
            (
                "find ~/Documents -maxdepth 4 -iname '*orçamento*.pdf' 2>/dev/null | head -20",
                true,
            ),
            (
                "grep -rn 'Nota fiscal' \"$HOME/Documents\" 2>&1 | head -40",
                true,
            ),
            ("ls -la 2> '/dev/null' /tmp && pwd; echo fim", true),
            ("ls -la 2>/dev/null || pwd 2>&1", true),
            ("ls -d $HOME/Documents; ls \"Dossiê de notas\"", true),
            ("ls -d ${HOME}/Documents\npwd", true),
            ("cd \"$HOME\" && ls -la 2>/dev/null | head", true),
            ("cd \"$HOME\"; ls 2>/dev/null", true),
            ("printf '%s' 'valor $LOCAL'", true),
            ("ls > /tmp/saida.txt", false),
            ("ls > /dev/null", false),
            ("ls 2 > /dev/null", false),
            ("ls 2>>/dev/null", false),
            ("ls 2>&3", false),
            ("ls 2>/dev/null >/tmp/saida.txt", false),
            ("ls $LOCAL", false),
            ("ls \"${HOME:-/tmp}\"", false),
            ("ls \"$(pwd)\"", false),
            ("ls `pwd`", false),
            ("cat <(pwd)", false),
            ("cat <<EOF\nlinha\nEOF", false),
            ("echo primeiro & echo segundo", false),
            ("eval 'echo exemplo' 2>/dev/null", false),
            ("bash -c 'echo exemplo'", false),
            ("ls \"aspas abertas", false),
            ("ls &&", false),
            ("ls a\u{a0}b", false),
            ("ls a\0b", false),
            ("ls \\\n-a", false),
            ("cd \"$HOME\" | pwd", false),
            ("cd \"$HOME/.ssh\" && ls", false),
            ("cat \"$HOME/.ssh/id_rsa\" 2>/dev/null", false),
            ("find /tmp -name '*.tmp' -delete 2>/dev/null", false),
            ("touch /etc/exemplo 2>/dev/null", false),
            ("curl https://example.com 2>/dev/null", false),
        ];
        for (command, auto) in cases {
            let verdict = evaluate(command, &temp_root());
            assert_eq!(verdict.is_auto(), auto, "{command:?}: {verdict:?}");
        }
    }

    #[test]
    fn argumentos_distinguem_aspas_expansao_barras_e_curingas() {
        let result = parse(
            r#"echo "$HOME/a b" '$HOME' "~/a" a\ b "a\q" "*.md" *.md"#,
            Some("/Users/Conta local"),
        )
        .unwrap();
        let args: Vec<_> = result[0]
            .args
            .iter()
            .map(|arg| (arg.text.as_str(), arg.glob))
            .collect();
        assert_eq!(
            args,
            [
                ("echo", false),
                ("/Users/Conta local/a b", false),
                ("$HOME", false),
                ("~/a", false),
                ("a b", false),
                (r"a\q", false),
                ("*.md", false),
                ("*.md", true),
            ],
        );
        assert!(result[0].args.iter().all(|arg| !arg.expand_tilde));
        assert!(parse("echo $HOME", Some("/Users/Conta local")).is_err());
    }

    #[test]
    fn cd_confere_destino_e_usa_a_pasta_nos_argumentos_relativos() {
        let sandbox = temp_root().join(format!("neo-shadow-{}", std::process::id()));
        let project = sandbox.join("projeto com espaços");
        std::fs::create_dir_all(&project).unwrap();
        std::fs::write(project.join(".env"), b"teste").unwrap();

        assert!(evaluate("cd './projeto com espaços' && ls", &sandbox).is_auto());
        assert!(!evaluate("cd './projeto com espaços' && cat .env", &sandbox).is_auto());
        assert!(!evaluate("cd ./pasta-ausente && pwd", &sandbox).is_auto());
        assert!(!evaluate("cd . && echo ok; cd ./outra && echo ok", &sandbox).is_auto());

        std::fs::remove_dir_all(sandbox).unwrap();
    }

    /// `for` e `$(…)` dos comandos reais do log (08/12), reescritos numa pasta de teste.
    #[test]
    fn for_e_substituicao_de_comando() {
        let base = temp_root().join(format!("neo-shadow-for-{}", std::process::id()));
        let notas = base.join("notas");
        let chaves = base.join("chaves");
        std::fs::create_dir_all(&notas).unwrap();
        std::fs::create_dir_all(&chaves).unwrap();
        std::fs::write(notas.join("a.txt"), b"fim").unwrap();
        std::fs::write(notas.join("b c.txt"), b"x").unwrap();
        std::fs::write(chaves.join("leia.txt"), b"x").unwrap();
        std::fs::write(chaves.join("id_rsa"), b"segredo").unwrap();
        let n = notas.display();
        let k = chaves.display();

        let auto = [
            format!(r#"for f in {n}/*.txt; do printf '\n--- %s ---\n' "$f"; cat "$f"; done"#),
            format!(r#"for f in {n}/*.txt; do printf '\n--- %s ---\n' "$(basename "$f")"; cat "$f"; done"#),
            format!(r#"for f in {n}/*.txt; do echo "== $f =="; wc -l "$f"; done | head -40"#),
            format!(r#"for d in "{n}" "{k}/leia.txt"; do ls -la "$d"; done"#),
            format!(r#"for f in {n}/a.txt; do head -5 $f; done"#),
            format!(r#"echo "Total: $(ls {n} | wc -l)""#),
            format!(r#"printf "%s\t%s\n" "$(du -sh {n} 2>/dev/null | cut -f1)" "{n}""#),
            format!(r#"echo "$(date)"; echo $(ls {n})"#),
            format!(r#"grep -n "fim$" {n}/a.txt"#),
            format!(r#"ls -d {n}/*/ 2>/dev/null; cat {n}/*.txt"#),
        ];
        for command in &auto {
            let verdict = evaluate(command, &base);
            assert!(verdict.is_auto(), "devia rodar sozinho: {command} -> {verdict:?}");
        }

        let ask = [
            // O curinga casa uma chave: cada arquivo casado é conferido.
            format!("cat {k}/*"),
            format!(r#"for f in {k}/*; do cat "$f"; done"#),
            format!(r#"for f in {n}/*.txt; do rm "$f"; done"#),
            // Sem aspas, o nome casado ainda é dividido: não dá para saber o alvo.
            format!("for f in {n}/*.txt; do cat $f; done"),
            format!(r#"for f in $(ls {n}); do cat "$f"; done"#),
            "for f; do echo \"$f\"; done".to_string(),
            "select f in a b; do echo \"$f\"; done".to_string(),
            format!(r#"for d in {n}; do cd "$d" && ls; done"#),
            // `$(…)` em programa que abre caminho, como programa, no formato do printf.
            format!(r#"cat "$(echo {n}/a.txt)""#),
            format!("$(echo ls) {n}"),
            format!(r#"printf "$(cat {n}/a.txt)""#),
            "printf -v PATH '%s' /tmp; ls".to_string(),
            // O que roda dentro do `$(…)` passa pela política.
            format!("echo $(rm -rf {n})"),
            format!("echo \"$(cat {k}/id_rsa)\""),
            format!(r#"echo "$(cd {n} && ls)""#),
            "echo `pwd`".to_string(),
            "echo $((1 + 2))".to_string(),
            format!("ls {n}/*/*.txt"),
        ];
        for command in &ask {
            let verdict = evaluate(command, &base);
            assert!(!verdict.is_auto(), "devia perguntar: {command} -> {verdict:?}");
        }

        std::fs::remove_dir_all(base).unwrap();
    }

    /// `while read` e `if`, inclusive o `while` do log de 08/12 (lista em arquivo).
    #[test]
    fn while_read_e_if() {
        let base = temp_root().join(format!("neo-shadow-while-{}", std::process::id()));
        let notas = base.join("notas");
        let chaves = base.join("chaves");
        std::fs::create_dir_all(&notas).unwrap();
        std::fs::create_dir_all(&chaves).unwrap();
        std::fs::write(notas.join("a.txt"), b"fim").unwrap();
        std::fs::write(chaves.join("id_rsa"), b"segredo").unwrap();
        let lista = base.join("lista.txt");
        std::fs::write(&lista, format!("{}\n{}\n", notas.display(), base.display())).unwrap();
        let lista_ruim = base.join("lista-ruim.txt");
        std::fs::write(&lista_ruim, format!("{}\n", chaves.join("id_rsa").display())).unwrap();
        let (n, k, l, lr) = (notas.display(), chaves.display(), lista.display(), lista_ruim.display());

        let auto = [
            format!(r#"while IFS= read -r d; do printf "%s\t%s\n" "$(du -sh "$d" 2>/dev/null | cut -f1)" "$d"; done < {l}; echo "---""#),
            format!(r#"while read -r d; do ls "$d"; done < {l}"#),
            format!(r#"ls {n} | while IFS= read -r f; do echo "== $f =="; done"#),
            format!(r#"find {n} -name '*.txt' | while read -r f; do echo "$f"; done | head"#),
            format!(r#"if [ -d "{n}" ]; then ls {n}; else echo nao; fi"#),
            format!(r#"if [ -f {n}/a.txt ] && [ -s {n}/a.txt ]; then cat {n}/a.txt; fi"#),
            format!(r#"if [[ -d {n} && ! -L {n} ]]; then echo ok; elif [[ -f {n} ]]; then echo f; else echo nada; fi"#),
            format!(r#"if ! grep -q fim {n}/a.txt; then echo sem; fi"#),
            format!(r#"if test -d {n}; then echo d; fi"#),
            format!(r#"[ -d {n} ] && echo existe || echo nao"#),
            format!(r#"for d in {n}; do if [ -d "$d" ]; then ls "$d"; fi; done"#),
            format!(r#"if [ "$(ls {n} | wc -l)" -gt 0 ]; then echo tem; fi"#),
            format!(r#"if [ "$(uname)" = "Darwin" ]; then echo mac; fi"#),
        ];
        for command in &auto {
            let verdict = evaluate(command, &base);
            eprintln!("AUTO {:60.60} -> {}", command.replace(&base.display().to_string(), "B"), verdict.reason());
            assert!(verdict.is_auto(), "devia rodar sozinho: {command} -> {verdict:?}");
        }

        let ask = [
            // A entrada é o segredo, ou a lista aponta para ele.
            format!(r#"while read -r l; do echo "$l"; done < {k}/id_rsa"#),
            format!(r#"while read -r d; do cat "$d"; done < {lr}"#),
            // Variável opaca (vem de pipe) em programa que abre caminho.
            format!(r#"ls {n} | while read -r f; do cat "$f"; done"#),
            // Lista reescrita no mesmo comando: o arquivo conferido não é o que será lido.
            format!(r#"cp {lr} {l}.novo; while read -r d; do ls "$d"; done < {l}"#),
            // Formas fora da política.
            format!(r#"while read d; do ls "$d"; done < {l}"#),
            format!(r#"while read -r a b; do ls "$a"; done < {l}"#),
            format!(r#"while true; do echo x; done"#),
            format!(r#"until read -r d; do ls; done < {l}"#),
            format!(r#"while read -r d; do ls "$d"; done < lista.txt"#),
            format!(r#"while read -r d; do ls "$d"; done <<< "{n}""#),
            format!(r#"while read -r d; do rm "$d"; done < {l}"#),
            format!(r#"while IFS=: read -r d; do ls "$d"; done < {l}"#),
            // if: o que está nos ramos e na condição passa pela política.
            format!(r#"if [ -d {n} ]; then rm -rf {n}; fi"#),
            format!(r#"if [ -d {n} ]; then ls; else rm -rf {n}; fi"#),
            format!(r#"if rm {n}/a.txt; then echo ok; fi"#),
            format!(r#"if [ -d {n} ]; then cd {n}; fi; ls"#),
            format!(r#"if [ "$(rm -rf {n})" ]; then echo x; fi"#),
            format!(r#"if [[ "$(cat {k}/id_rsa)" == x ]]; then echo x; fi"#),
            format!(r#"if [[ -d {n} ]]; then cat {k}/id_rsa; fi"#),
            "if [[ $x =~ $(rm a) ]]; then echo; fi".to_string(),
        ];
        for command in &ask {
            let verdict = evaluate(command, &base);
            eprintln!("ASK  {:60.60} -> {:.100}", command.replace(&base.display().to_string(), "B"), verdict.reason().replace(&base.display().to_string(), "B"));
            assert!(!verdict.is_auto(), "devia perguntar: {command} -> {verdict:?}");
        }

        std::fs::remove_dir_all(base).unwrap();
    }
}

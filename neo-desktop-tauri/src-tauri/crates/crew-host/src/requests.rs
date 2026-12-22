use crate::{paths, write_private};
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};
use uuid::Uuid;

pub(super) const COMMANDS: &str = include_str!("review_commands.txt");

pub(super) struct Requests {
    pub journal: PathBuf,
    pub window: Duration,
}

fn clock() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
}

pub(super) fn pending(journal: &Path) -> Option<Value> {
    serde_json::from_str(&paths::private_file(&journal.join("pending.json")).ok()?).ok()
}

pub(super) fn answer(journal: &Path, id: Uuid, value: &Value) -> Result<(), String> {
    let name = journal.join(format!("answer-{id}.json"));
    let body = serde_json::to_vec(value).map_err(|_| "Resposta inválida")?;
    if let Ok(previous) = paths::private_file(&name) {
        return if previous.as_bytes() == body {
            Ok(())
        } else {
            Err("O pedido já recebeu outra resposta".into())
        };
    }
    let request = pending(journal).ok_or("O pedido já foi encerrado")?;
    if request["id"] != id.to_string()
        || request["expires_at"].as_u64().unwrap_or_default() <= clock()
    {
        return Err("O pedido já foi encerrado".into());
    }
    let draft = journal.join(format!("reply-{}.tmp", Uuid::new_v4()));
    write_private(&draft, &body)?;
    let renamed =
        std::fs::rename(&draft, &name).map_err(|_| "Falha ao registrar a resposta".to_owned());
    if renamed.is_err() {
        let _ = std::fs::remove_file(&draft);
    }
    renamed
}

pub(super) struct Pending<'a> {
    pub id: Uuid,
    pub journal: &'a Path,
}

impl Pending<'_> {
    pub fn read(&self) -> Option<Value> {
        let path = self.journal.join(format!("answer-{}.json", self.id));
        serde_json::from_str(&paths::private_file(&path).ok()?).ok()
    }
}

impl Drop for Pending<'_> {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.journal.join("pending.json"));
        let _ = std::fs::remove_file(self.journal.join(format!("answer-{}.json", self.id)));
    }
}

impl Requests {
    pub fn open(&self, kind: &str, message: &str, fields: Value) -> Result<Pending<'_>, String> {
        let id = Uuid::new_v4();
        let body = serde_json::to_vec(&json!({
            "id":id, "kind":kind, "message":message, "fields":fields,
            "expires_at":clock().saturating_add(self.window.as_secs())
        }))
        .map_err(|_| "Pedido inválido")?;
        write_private(&self.journal.join("pending.json"), &body)?;
        Ok(Pending {
            id,
            journal: &self.journal,
        })
    }
}

pub(super) struct Form {
    fields: Vec<Field>,
}
struct Field {
    key: String,
    label: String,
    description: Option<String>,
    options: Option<Vec<Choice>>,
    multiple: bool,
    boolean: bool,
    required: bool,
    companion: Option<usize>,
}
struct Choice {
    value: String,
    label: String,
    description: Option<String>,
}

impl Choice {
    fn new(value: &str, label: &str, description: Option<&str>) -> Self {
        Self {
            value: value.into(),
            label: label.chars().take(200).collect(),
            description: description.map(|text| text.chars().take(300).collect()),
        }
    }
}

impl Form {
    pub fn parse(params: &Value) -> Option<Self> {
        let schema = &params["requestedSchema"];
        let properties = schema["properties"].as_object()?;
        if params["mode"] != "form"
            || schema["type"] != "object"
            || properties.is_empty()
            || properties.len() > 12
        {
            return None;
        }
        let mut fields: Vec<Field> = Vec::new();
        for (key, body) in properties {
            let title = body["title"]
                .as_str()
                .filter(|title| !title.trim().is_empty());
            let description = body["description"].as_str();
            let label = title.or(description).unwrap_or(key);
            let multiple = body["type"] == "array";
            let boolean = body["type"] == "boolean";
            if !multiple && !boolean && body["type"] != "string" {
                return None;
            }
            let choices = if multiple { &body["items"] } else { body };
            let options = if let Some(items) = choices["oneOf"]
                .as_array()
                .or_else(|| choices["anyOf"].as_array())
            {
                Some(
                    items
                        .iter()
                        .map(|item| {
                            let value = item["const"].as_str()?;
                            Some(Choice::new(
                                value,
                                item["title"]
                                    .as_str()
                                    .filter(|title| !title.trim().is_empty())
                                    .unwrap_or(value),
                                item["description"].as_str(),
                            ))
                        })
                        .collect::<Option<Vec<_>>>()?,
                )
            } else if let Some(items) = choices["enum"].as_array() {
                Some(
                    items
                        .iter()
                        .map(|item| item.as_str().map(|value| Choice::new(value, value, None)))
                        .collect::<Option<Vec<_>>>()?,
                )
            } else {
                None
            };
            if (multiple && options.is_none())
                || options.as_ref().is_some_and(|items| {
                    items.is_empty()
                        || items.len() > 12
                        || items
                            .iter()
                            .any(|choice| choice.value.chars().count() > 200)
                })
            {
                return None;
            }
            // Claude attaches a free-text answer to each question via the indexed companion key.
            let companion = key
                .strip_suffix("_custom")
                .filter(|parent| {
                    parent
                        .strip_prefix("question_")
                        .is_some_and(|index| index.parse::<usize>().is_ok())
                })
                .filter(|_| !boolean && options.is_none())
                .and_then(|parent| {
                    fields
                        .iter()
                        .position(|field| field.key == parent && field.options.is_some())
                });
            fields.push(Field {
                key: key.clone(),
                label: label.chars().take(300).collect(),
                description: description
                    .filter(|text| title.is_some() && *text != label)
                    .map(|text| text.chars().take(300).collect()),
                options,
                multiple,
                boolean,
                required: schema["required"]
                    .as_array()
                    .is_some_and(|keys| keys.iter().any(|name| name == key.as_str())),
                companion,
            });
        }
        Some(Self { fields })
    }

    pub fn describe(&self) -> Value {
        Value::Array(
            self.fields
                .iter()
                .enumerate()
                .map(|(id, field)| {
                    json!({
                        "id":id.to_string(), "label":field.label, "description":field.description,
                        "choices":field.options.as_ref().map(|options| options.iter().map(|choice| &choice.label).collect::<Vec<_>>()),
                        "choice_descriptions":field.options.as_ref().map(|options| options.iter().map(|choice| &choice.description).collect::<Vec<_>>()),
                        "multiple":field.multiple, "boolean":field.boolean, "required":field.required,
                        "companion_of":field.companion.map(|parent| parent.to_string()),
                    })
                })
                .collect(),
        )
    }

    pub fn fill(&self, values: &Value) -> Option<Value> {
        let mut content = Map::new();
        for (key, value) in values.as_object()? {
            let field = self.fields.get(key.parse::<usize>().ok()?)?;
            let item = match &field.options {
                Some(options) if field.multiple => Value::Array(
                    value
                        .as_array()?
                        .iter()
                        .map(|x| {
                            options
                                .get(usize::try_from(x.as_u64()?).ok()?)
                                .map(|choice| json!(choice.value))
                        })
                        .collect::<Option<Vec<_>>>()?,
                ),
                Some(options) => json!(options.get(usize::try_from(value.as_u64()?).ok()?)?.value),
                None if field.boolean => json!(value.as_bool()?),
                None => json!(value.as_str()?.trim()),
            };
            content.insert(field.key.clone(), item);
        }
        self.fields
            .iter()
            .all(|field| !field.required || content.contains_key(&field.key))
            .then_some(Value::Object(content))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn question_labels_and_companion_preserve_provider_values() {
        let form = Form::parse(&json!({
            "mode": "form",
            "requestedSchema": {
                "type": "object",
                "properties": {
                    "question_0": {"type":"string","title":"Área","description":"Qual área?",
                        "oneOf":[{"const":"ui","title":"Desktop","description":"Interface da Oficina"}]},
                    "question_0_custom": {"type":"string","title":"Other"},
                    "question_1": {"type":"array","title":"Testes","items":{"anyOf":[
                        {"const":"smoke","title":"Rápido"},{"const":"e2e","title":"Completo"}
                    ]}},
                },
                "required":["question_1"]
            }
        }))
        .unwrap();
        let fields = form.describe();
        assert_eq!(fields[0]["label"], "Área");
        assert_eq!(fields[0]["description"], "Qual área?");
        assert_eq!(fields[0]["choices"], json!(["Desktop"]));
        assert_eq!(
            fields[0]["choice_descriptions"],
            json!(["Interface da Oficina"])
        );
        assert_eq!(fields[1]["companion_of"], "0");
        assert_eq!(fields[2]["required"], true);
        assert_eq!(
            form.fill(&json!({"0":0,"1":"  Um detalhe  ","2":[0,1]})),
            Some(json!({
                "question_0":"ui","question_0_custom":"Um detalhe","question_1":["smoke","e2e"]
            }))
        );
        assert_eq!(
            form.fill(&json!({"1":"Documentação","2":[1]})),
            Some(json!({"question_0_custom":"Documentação","question_1":["e2e"]}))
        );
        assert_eq!(form.fill(&json!({"0":0})), None);
    }
}

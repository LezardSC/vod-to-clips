//! Turns the `claude -p --output-format stream-json` lines into UI events.

use serde::Serialize;
use serde_json::Value;

use crate::lang::tr;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub enum Step {
    Select,
    Layouts,
    Validate,
    Edit,
    Subtitles,
}

#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(tag = "kind", content = "data")]
pub enum UiEvent {
    Session(String),
    /// Assistant text, `RENDER:` line removed.
    Say(String),
    Step(Step),
    RenderRequest(Vec<u32>),
    Quota {
        five_hour: f32,
        seven_day: f32,
    },
    Finished {
        ok: bool,
        error: Option<String>,
    },
}

/// Parses one stream line. Never panics: malformed or unknown lines give no event.
///
/// Only the main agent counts: subagent messages (non-null `parent_tool_use_id`) are
/// ignored, so a subagent's text or its own `factory` calls never reach the UI.
/// A `RENDER:` line is hidden from `Say` and only a `result` line turns it into a
/// `RenderRequest`. One process can emit several `result` lines (background tasks):
/// the runner keeps the last one.
pub fn parse_line(line: &str) -> Vec<UiEvent> {
    let Ok(v) = serde_json::from_str::<Value>(line) else {
        return Vec::new();
    };
    match v["type"].as_str() {
        Some("system") if v["subtype"] == "init" => v["session_id"]
            .as_str()
            .map(|id| vec![UiEvent::Session(id.to_owned())])
            .unwrap_or_default(),
        Some("assistant") if v["parent_tool_use_id"].is_null() => assistant(&v),
        Some("rate_limit_event") => quota(&v).into_iter().collect(),
        Some("result") => result(&v),
        _ => Vec::new(),
    }
}

fn assistant(v: &Value) -> Vec<UiEvent> {
    let Some(blocks) = v["message"]["content"].as_array() else {
        return Vec::new();
    };
    blocks
        .iter()
        .filter_map(|b| match b["type"].as_str() {
            Some("text") => {
                let (text, _) = split_render(b["text"].as_str()?);
                (!text.is_empty()).then(|| UiEvent::Say(text.to_owned()))
            }
            Some("tool_use") => tool_step(b).map(UiEvent::Step),
            _ => None,
        })
        .collect()
}

fn tool_step(block: &Value) -> Option<Step> {
    let input = &block["input"];
    match block["name"].as_str()? {
        "Agent" | "Task" => match input["subagent_type"].as_str()? {
            "clip-selector" => Some(Step::Select),
            "layout-checker" => Some(Step::Layouts),
            "clip-editor" => Some(Step::Edit),
            "subtitle-checker" => Some(Step::Subtitles),
            _ => None,
        },
        "Bash" | "PowerShell" => {
            let command = input["command"].as_str()?;
            if command.contains("factory layouts") {
                Some(Step::Layouts)
            } else if command.contains("factory moments") {
                Some(Step::Validate)
            } else {
                None
            }
        }
        _ => None,
    }
}

fn quota(v: &Value) -> Option<UiEvent> {
    let windows = &v["rate_limit_info"]["unifiedWindows"];
    Some(UiEvent::Quota {
        five_hour: windows["five_hour"]["utilization"].as_f64()? as f32,
        seven_day: windows["seven_day"]["utilization"].as_f64()? as f32,
    })
}

fn result(v: &Value) -> Vec<UiEvent> {
    let text = v["result"].as_str().unwrap_or_default();
    let ok = v["subtype"] == "success" && v["is_error"] == false;
    let mut events = Vec::new();
    if let (true, (_, Some(ids))) = (ok, split_render(text)) {
        events.push(UiEvent::RenderRequest(ids));
    }
    let error = (!ok).then(|| {
        if !text.trim().is_empty() {
            text.trim().to_owned()
        } else if let Some(subtype) = v["subtype"].as_str() {
            subtype.to_owned()
        } else {
            tr(
                "Claude s'est arrêté sans explication.",
                "Claude stopped without explanation.",
            )
            .to_owned()
        }
    });
    events.push(UiEvent::Finished { ok, error });
    events
}

/// Splits a trailing `RENDER: 1,3` line off `text`. Without a valid one, `text` is
/// returned trimmed and no ids.
fn split_render(text: &str) -> (&str, Option<Vec<u32>>) {
    let text = text.trim_end();
    let (head, last) = text.rsplit_once('\n').unwrap_or(("", text));
    let ids = last
        .trim()
        .strip_prefix("RENDER:")
        .and_then(|rest| {
            rest.split(',')
                .map(|id| id.trim().parse::<u32>().ok())
                .collect::<Option<Vec<_>>>()
        })
        .filter(|ids| !ids.is_empty());
    match ids {
        Some(ids) => (head.trim_end(), Some(ids)),
        None => (text, None),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture(name: &str) -> Vec<UiEvent> {
        let path = format!("{}/tests/fixtures/{name}", env!("CARGO_MANIFEST_DIR"));
        std::fs::read_to_string(path)
            .unwrap()
            .lines()
            .flat_map(parse_line)
            .collect()
    }

    fn steps(events: &[UiEvent]) -> Vec<Step> {
        events
            .iter()
            .filter_map(|e| match e {
                UiEvent::Step(s) => Some(*s),
                _ => None,
            })
            .collect()
    }

    fn says(events: &[UiEvent]) -> Vec<&str> {
        events
            .iter()
            .filter_map(|e| match e {
                UiEvent::Say(s) => Some(s.as_str()),
                _ => None,
            })
            .collect()
    }

    #[test]
    fn session_id_from_init() {
        let events = fixture("stream_turn1.jsonl");
        assert_eq!(events[0], UiEvent::Session("sess-1".into()));
    }

    #[test]
    fn text_becomes_say() {
        let events = fixture("stream_turn1.jsonl");
        assert_eq!(
            says(&events),
            [
                "I didn't rerun the preparation, the app already did it. There are already 4 moments: should I reuse them or run a new selection?"
            ]
        );
    }

    #[test]
    fn subagent_text_and_tools_are_ignored() {
        let events = fixture("stream_turn2.jsonl");
        assert!(!says(&events).iter().any(|s| s.contains("The boxes fit")));
        // clip-editor runs `factory moments` itself: no Validate step in turn 3.
        assert!(!steps(&fixture("stream_turn3.jsonl")).contains(&Step::Validate));
    }

    #[test]
    fn render_line_is_extracted_and_hidden() {
        let events = fixture("stream_turn3.jsonl");
        assert_eq!(
            says(&events),
            ["Clips 1 and 3 are edited.\n\nStarting the render."]
        );
        let tail = &events[events.len() - 2..];
        assert_eq!(
            tail,
            [
                UiEvent::RenderRequest(vec![1, 3]),
                UiEvent::Finished {
                    ok: true,
                    error: None
                }
            ]
        );
        let renders = events
            .iter()
            .filter(|e| matches!(e, UiEvent::RenderRequest(_)))
            .count();
        assert_eq!(
            renders, 1,
            "only the result line carries the render request"
        );
    }

    #[test]
    fn render_line_needs_ids() {
        let line =
            r#"{"type":"result","subtype":"success","is_error":false,"result":"RENDER: \n"}"#;
        assert_eq!(
            parse_line(line),
            [UiEvent::Finished {
                ok: true,
                error: None
            }]
        );
    }

    #[test]
    fn agent_call_maps_to_step() {
        for (name, agent, step) in [
            ("Agent", "clip-selector", Step::Select),
            ("Task", "layout-checker", Step::Layouts),
            ("Agent", "clip-editor", Step::Edit),
            ("Agent", "subtitle-checker", Step::Subtitles),
        ] {
            let line = format!(
                r#"{{"type":"assistant","parent_tool_use_id":null,"message":{{"content":[{{"type":"tool_use","name":"{name}","input":{{"subagent_type":"{agent}"}}}}]}}}}"#
            );
            assert_eq!(parse_line(&line), [UiEvent::Step(step)], "{agent}");
        }
        assert_eq!(
            steps(&fixture("stream_turn3.jsonl")),
            [Step::Edit, Step::Subtitles]
        );
    }

    #[test]
    fn bash_moments_maps_to_validate() {
        assert_eq!(
            steps(&fixture("stream_turn2.jsonl")),
            [Step::Layouts, Step::Layouts, Step::Validate]
        );
        let check = r#"{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"uv run python -m factory check moments x.mp4"}}]}}"#;
        assert_eq!(parse_line(check), []);
    }

    #[test]
    fn quota_from_rate_limit_event() {
        let events = fixture("stream_turn1.jsonl");
        assert!(events.contains(&UiEvent::Quota {
            five_hour: 0.1,
            seven_day: 0.33
        }));
    }

    #[test]
    fn several_results_in_one_process() {
        let finished = fixture("stream_turn2.jsonl")
            .into_iter()
            .filter(|e| matches!(e, UiEvent::Finished { .. }))
            .count();
        assert_eq!(finished, 2);
    }

    #[test]
    fn result_error_finishes_not_ok() {
        let events = fixture("stream_error.jsonl");
        assert_eq!(
            events.last(),
            Some(&UiEvent::Finished {
                ok: false,
                error: Some("API Error: 529 overloaded".into())
            })
        );
    }

    #[test]
    fn malformed_line_is_ignored() {
        let events = fixture("stream_malformed.jsonl");
        // Only the bare `{"type":"result"}` line means something: a result we cannot trust.
        assert_eq!(events.len(), 1);
        assert!(matches!(events[0], UiEvent::Finished { ok: false, .. }));
    }

    #[test]
    fn unknown_event_is_ignored() {
        for line in [
            r#"{"type":"system","subtype":"hook_started"}"#,
            r#"{"type":"system","subtype":"task_progress"}"#,
            r#"{"type":"user","message":{"content":[]}}"#,
            r#"{"type":"stream_event","event":{}}"#,
            r#"{"type":"assistant","message":{"content":[{"type":"thinking","thinking":"x"}]}}"#,
        ] {
            assert_eq!(parse_line(line), [], "{line}");
        }
    }
}

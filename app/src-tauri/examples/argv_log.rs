//! Test helper for the Windows `fake_claude.cmd`: like npm's `claude.cmd` shim handing `%*`
//! to node, the batch file hands its arguments to this program, so the logged prompt is
//! what a real CLI would parse, batch escaping included.
//!
//! Appends `<prompt>|<resumed session>`, then `CLAUDE_FACTORY_LANG=<FACTORY_LANG>`, to `FAKE_ARGS_LOG`.

use std::io::Write;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let after = |flag: &str| {
        args.iter()
            .position(|a| a == flag)
            .and_then(|i| args.get(i + 1))
            .cloned()
            .unwrap_or_default()
    };
    let Some(log) = std::env::var_os("FAKE_ARGS_LOG") else {
        return;
    };
    let mut file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(log)
        .expect("open FAKE_ARGS_LOG");
    writeln!(file, "{}|{}", after("-p"), after("-r")).expect("write FAKE_ARGS_LOG");
    let lang = std::env::var("FACTORY_LANG").unwrap_or_default();
    writeln!(file, "CLAUDE_FACTORY_LANG={lang}").expect("write FAKE_ARGS_LOG");
}

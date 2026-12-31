"""Generate shell completion from the live CLI parser. No third-party dependency."""

from __future__ import annotations

import argparse


def add_parser(subparsers):
    parser = subparsers.add_parser("completion", help="print a shell completion script")
    parser.add_argument("shell", choices=("bash", "zsh"))
    return parser


def run(args) -> int:
    from langparse.cli import build_parser

    print(_script(build_parser(), args.shell))
    return 0


def _reply(words: str, indent: str) -> str:
    return f'{indent}COMPREPLY=($(compgen -W "{words}" -- "$cur"))'


def _options(parser, name):
    opts, choices = [], {}
    for action in parser._actions:
        opts.extend(action.option_strings)
        if not action.choices:
            continue
        values = " ".join(str(choice) for choice in action.choices)
        if action.option_strings:
            choices[action.option_strings[-1]] = values
        else:
            choices[name] = values
    return opts, choices


def _script(parser, shell: str) -> str:
    subs = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            subs = action.choices
            break
    top = " ".join([*subs, "--version", "--help"])
    lines = [
        "_langparse() {",
        "    local cur prev sub opts",
        '    cur="${COMP_WORDS[COMP_CWORD]}"',
        '    prev="${COMP_WORDS[COMP_CWORD-1]}"',
        '    if [ "$COMP_CWORD" -eq 1 ]; then',
        _reply(top, "        "),
        "        return",
        "    fi",
        '    sub="${COMP_WORDS[1]}"',
        '    case "$sub" in',
    ]
    for name, sub in subs.items():
        opts, choices = _options(sub, name)
        lines.append(f"        {name})")
        if choices:
            lines.append('            case "$prev" in')
            for trigger, values in choices.items():
                lines.append(f"                {trigger})")
                lines.append(_reply(values, "                    "))
                lines.append("                    return ;;")
            lines.append("            esac")
        lines.append(f'            opts="{" ".join(opts)}" ;;')
    lines.extend(
        [
            "    esac",
            _reply("$opts", "    "),
            "}",
            "complete -F _langparse langparse",
        ]
    )
    body = "\n".join(lines)
    if shell == "zsh":
        return (
            "#compdef langparse\n"
            "# Install: langparse completion zsh > ~/.zfunc/_langparse (with ~/.zfunc on fpath)\n"
            "autoload -U +X bashcompinit && bashcompinit\n" + body
        )
    return '# Install: eval "$(langparse completion bash)"\n' + body

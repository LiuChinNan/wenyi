import os
import re

patterns = {
    "line_starts_with_bang": re.compile(r"^\s*!"),
    "backticks": re.compile(r"`"),
    "command_substitution": re.compile(r"\$\("),
    "heredoc": re.compile(r"<<"),
}

directories = [".opencode/commands", ".opencode/prompts"]

results = []

for directory in directories:
    if not os.path.exists(directory):
        continue
    for root, dirs, files in os.walk(directory):
        for filename in files:
            if filename.endswith(".md"):
                filepath = os.path.join(root, filename)
                with open(filepath, "r") as f:
                    in_code_block = False
                    for i, line in enumerate(f, 1):
                        if line.strip().startswith("```") or line.strip().startswith(
                            "~~~"
                        ):
                            in_code_block = not in_code_block

                        for name, pattern in patterns.items():
                            if pattern.search(line):
                                results.append(
                                    {
                                        "file": filepath,
                                        "line_number": i,
                                        "content": line.strip(),
                                        "pattern": name,
                                        "in_code_block": in_code_block,
                                    }
                                )

for res in results:
    print(
        f"{res['file']}:{res['line_number']} [{res['pattern']}] (in_code_block={res['in_code_block']}): {res['content']}"
    )

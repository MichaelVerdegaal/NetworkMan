import ast
from pathlib import Path

path = Path("c:/Projects/temp/NetworkMan/networkman/constants.py")
source = path.read_text()
tree = ast.parse(source)

numbers = ast.literal_eval(tree.body[0].value)
names = ast.literal_eval(tree.body[1].value)


def format_dict(name: str, mapping: dict[int, str]) -> str:
    lines = [f'{name}: dict[int, str] = {{']
    for number, value in mapping.items():
        if 148 <= number <= 252:
            default = mapping[148]
            lines.append(f"\t**{{number: {default!r} for number in range(148, 253)}},")
            break
        lines.append(f"\t{number}: {value!r},")
    for number in range(253, 256):
        lines.append(f"\t{number}: {mapping[number]!r},")
    lines.append("}")
    return "\n".join(lines)


path.write_text(format_dict("PROTOCOL_NUMBERS", numbers) + "\n\n" + format_dict("PROTOCOL_NAMES", names) + "\n")
print("Done")

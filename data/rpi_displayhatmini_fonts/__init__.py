from pathlib import Path
from typing import Literal, overload


@overload
def path_to(*components: str, verify: Literal[False]) -> Path: ...


@overload
def path_to(*components: str, verify: Literal[True] = ...) -> Path | None: ...


def path_to(*components: str, verify: bool = True) -> Path | None:
    """
    Return the path to a file in this package.
    """
    path = Path(__file__).parent.joinpath(*components)

    if verify and not path.is_file():
        return None

    return path

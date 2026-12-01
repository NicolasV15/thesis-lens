"""Synthetic plotting script referencing demo thesis PDF outputs."""

OUTPUTS = [
    "beam_farfield.pdf",
    "beam_nearfield.pdf",
    "measured_sweep.pdf",
]


def main() -> None:
    print("Synthetic figure source script for:", ", ".join(OUTPUTS))


if __name__ == "__main__":
    main()

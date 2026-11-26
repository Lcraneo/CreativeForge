from core.evidence import report


def evaluate_pixel(grid, palette, contour):
    return report(
        "NOT_EVALUATED",
        "descriptive-metadata",
        issues=["Palette/grid metadata does not measure image quality"],
    )

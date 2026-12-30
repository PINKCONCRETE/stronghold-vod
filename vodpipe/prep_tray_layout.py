"""Equipment shelf geometry at the registered 1280 x 720 resolution."""
WIDE_X = 527
WIDE_PITCH = 89.25
WIDE_Y = 439


def pitch(origin):
    return WIDE_PITCH if origin == WIDE_X else 74

import os

import yaml

from tinypy.util import merge


def load(path):
    with open(path) as fh:
        data = yaml.safe_load(fh)
    return merge(data, {"env": os.environ.get("TINYPY_ENV", "dev")})


def dump(data):
    return yaml.dump(data, sort_keys=True)

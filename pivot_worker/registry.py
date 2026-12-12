"""Static, trusted worker extensions. Both entry points use the same duplicate policy."""

def register(mapping, name, value):
    if not name or name in mapping:
        raise ValueError(f'duplicate extension: {name}')
    mapping[name] = value
    return value


def extend(executors, rules):
    # Add trusted adapters here. Declarative executors use executor.toml instead.
    return None

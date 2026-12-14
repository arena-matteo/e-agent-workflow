def _cell(value):
    text = str(value)
    return '"%s"' % text if ',' in text else text


def to_csv(values):
    return ','.join(_cell(item) for item in values)

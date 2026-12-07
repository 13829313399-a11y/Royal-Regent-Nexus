"""New judgments are four-valued; historical storage and exports remain lossless."""
ALLOWED_INSPECTION_RESULTS = ('PASS', 'FAIL', 'PENDING', 'LG')
RESULTS = ('PASS', 'FAIL', 'PENDING', 'REJ', 'COND', 'HOLD', 'LG')
EDITABLE_RESULTS = ('', *ALLOWED_INSPECTION_RESULTS)


def is_historical_rejection(result):
    return isinstance(result, str) and result.upper() == 'REJ'


def workbench_result(result):
    """Only the historical REJ has a confirmed equivalent on the inspection desk."""
    return 'FAIL' if is_historical_rejection(result) else result

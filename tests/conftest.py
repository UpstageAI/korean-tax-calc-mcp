"""pytest 공용 픽스처 — call(tool, args) -> dict. 함수로 쓰려면 from tests._helpers import call."""
import pytest

from tests._helpers import call as _call
from tests._recalc import NO_ENGINE_REASON, OPT_IN_REASON, recalc_available, recalc_enabled


@pytest.fixture
def call():
    return _call


@pytest.fixture(scope="module")
def workbook_work_dir(tmp_path_factory):
    with pytest.MonkeyPatch.context() as env:
        env.setenv("KTCM_WORK_DIR", str(tmp_path_factory.getbasetemp()))
        yield


def pytest_configure(config):
    config.addinivalue_line("markers", "recalc: 표 계산기로 엑셀 수식을 다시 계산해 대조하는 시험")


def pytest_collection_modifyitems(items):
    if not recalc_enabled():
        skip = pytest.mark.skip(reason=OPT_IN_REASON)
        for item in items:
            if item.get_closest_marker("recalc") is not None:
                item.add_marker(skip)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    if item.get_closest_marker("recalc") is not None and recalc_enabled() and not recalc_available():
        pytest.skip(NO_ENGINE_REASON)

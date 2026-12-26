"""Step 13 tests: wave-1 connectors fail honestly with NOT_IMPLEMENTED instead of returning {}."""

from __future__ import annotations

import pytest

from core.connectors.wave1.quickbooks import QuickBooksConnector
from core.connectors.wave1.salesforce import SalesforceConnector
from core.connectors.wave1.sap_s4hana import SAPS4HANAConnector
from core.connectors.wave1.servicenow import ServiceNowConnector
from core.connectors.wave1.slack import SlackConnector
from core.connectors.wave1.snowflake import SnowflakeConnector
from core.connectors.wave1.workday import WorkdayConnector


def test_wave1_connectors_never_return_empty_success_in_live_mode() -> None:
    calls = [
        (QuickBooksConnector(is_sandbox=False, replay_mode=False), "create_invoice", [{"customer": "c1"}]),
        (SalesforceConnector(is_sandbox=False, replay_mode=False), "query_account", ["Acme"]),
        (SAPS4HANAConnector(is_sandbox=False, replay_mode=False), "get_gl_account", ["1000", "4000"]),
        (ServiceNowConnector(is_sandbox=False, replay_mode=False), "get_incident", ["INC001"]),
        (SlackConnector(is_sandbox=False, replay_mode=False), "post_message", ["#ops", "hi"]),
        (SnowflakeConnector(is_sandbox=False, replay_mode=False), "execute_query", ["SELECT 1"]),
        (WorkdayConnector(is_sandbox=False, replay_mode=False), "get_worker", ["W-1"]),
    ]
    for conn, method_name, args in calls:
        with pytest.raises(NotImplementedError, match="NOT_IMPLEMENTED"):
            getattr(conn, method_name)(*args)
        # Unconfigured sandbox (not replay) still fails closed with NOT_CONFIGURED
        sandbox_cls = type(conn)
        sc = sandbox_cls(is_sandbox=True, replay_mode=False)
        with pytest.raises(RuntimeError, match="NOT_CONFIGURED"):
            getattr(sc, method_name)(*args)

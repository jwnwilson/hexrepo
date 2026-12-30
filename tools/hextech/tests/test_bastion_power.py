from unittest.mock import MagicMock

import pytest

from hextech.domain.infra import bastion

BASTION_ID = "i-bastion"


@pytest.fixture
def ec2(monkeypatch):
    manager = MagicMock()
    monkeypatch.setattr(bastion, "AWSEc2Manager", lambda config: manager)
    return manager


@pytest.fixture
def ssm(monkeypatch):
    client = MagicMock()
    client.get_connection_status.return_value = {"Status": "connected"}
    monkeypatch.setattr(bastion.boto3, "client", lambda *args, **kwargs: client)
    monkeypatch.setattr(bastion.time, "sleep", lambda seconds: None)
    return client


def set_state(ec2, state):
    ec2.get_instances.return_value = [
        {"InstanceId": BASTION_ID, "State": {"Name": state}}
    ]


def test_start_waits_until_the_bastion_is_connected(ec2, ssm):
    set_state(ec2, "stopped")
    ssm.get_connection_status.side_effect = [
        {"Status": "notconnected"},
        {"Status": "connected"},
    ]

    bastion.start_bastion(MagicMock(), "default")

    ec2.get_instances.assert_called_once_with(
        tags={"Type": "bastion", "Environment": "default"}
    )
    ec2.start_instances.assert_called_once_with(instance_ids=[BASTION_ID])
    assert ssm.get_connection_status.call_count == 2


def test_start_waits_for_a_bastion_that_is_still_stopping(ec2, ssm):
    set_state(ec2, "stopping")

    bastion.start_bastion(MagicMock(), "default")

    ec2.client.get_waiter.assert_called_once_with("instance_stopped")
    ec2.start_instances.assert_called_once_with(instance_ids=[BASTION_ID])


def test_start_fails_when_the_bastion_never_connects(ec2, ssm):
    set_state(ec2, "stopped")
    ssm.get_connection_status.return_value = {"Status": "notconnected"}

    with pytest.raises(RuntimeError, match="didn't connect"):
        bastion.start_bastion(MagicMock(), "default")


def test_stop_stops_only_the_bastion(ec2):
    set_state(ec2, "running")

    bastion.stop_bastion(MagicMock(), "default")

    ec2.get_instances.assert_called_once_with(
        tags={"Type": "bastion", "Environment": "default"}
    )
    ec2.stop_instances.assert_called_once_with(instance_ids=[BASTION_ID])


def test_stop_waits_for_a_bastion_that_is_still_starting(ec2):
    set_state(ec2, "pending")

    bastion.stop_bastion(MagicMock(), "default")

    ec2.client.get_waiter.assert_called_once_with("instance_running")
    ec2.stop_instances.assert_called_once_with(instance_ids=[BASTION_ID])


@pytest.mark.parametrize("power", [bastion.start_bastion, bastion.stop_bastion])
def test_refuses_to_guess_between_several_bastions(ec2, ssm, power):
    ec2.get_instances.return_value = [
        {"InstanceId": name, "State": {"Name": "running"}} for name in ("i-1", "i-2")
    ]

    with pytest.raises(RuntimeError, match="Expected one bastion"):
        power(MagicMock(), "default")

    ec2.stop_instances.assert_not_called()

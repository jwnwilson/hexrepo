import os
import signal
import subprocess
import time
from contextlib import contextmanager
from typing import Any, List, Optional

import boto3
import typer
from hexrepo_cloud.compute import AWSEc2Manager, AWSEcsManager
from hexrepo_cloud.db import AWSRDSManager

from hextech.config import HexrepoConfig

from ..system import run_system_command

CONNECT_ATTEMPTS = 60
CONNECT_WAIT_SECONDS = 5


def ecs_exec_cli(
    config: HexrepoConfig,
    env: str,
    project: str,
    command: str,
):
    compute_manager: AWSEcsManager = AWSEcsManager(config.cloud_provider_config)

    cluster_name = f"{project}-ecs-{env}"
    service_name = cluster_name  # Service name is the same as cluster name in our setup

    try:
        task_id = compute_manager.get_task_id(cluster_name, service_name)
        compute_manager.execute_command(cluster_name, task_id, command)
    except ValueError as e:
        typer.echo(f"Failed to execute command: {str(e)}")
        raise typer.Abort(str(e))
    except Exception as e:
        typer.echo(f"Failed to execute command: {str(e)}")
        raise typer.Abort(f"Failed to execute command: {str(e)}")


def find_bastion(compute_manager: AWSEc2Manager, env: str) -> Any:
    instances = [
        instance
        for instance in compute_manager.get_instances(
            tags={"Type": "bastion", "Environment": env}
        )
        # AWS lists a deleted server for about an hour
        if instance["State"]["Name"] != "terminated"
    ]
    if len(instances) != 1:
        raise RuntimeError(f"Expected one bastion in {env}, found {len(instances)}")
    return instances[0]


def start_bastion(config: HexrepoConfig, env: str) -> None:
    """Start the bastion, and wait until a tunnel can be opened through it."""
    compute_manager = AWSEc2Manager(config.cloud_provider_config)
    instance = find_bastion(compute_manager, env)
    instance_id: str = instance["InstanceId"]
    if instance["State"]["Name"] == "stopping":
        # AWS refuses to start a server that is still stopping
        waiter = compute_manager.client.get_waiter("instance_stopped")
        waiter.wait(InstanceIds=[instance_id])
    compute_manager.start_instances(instance_ids=[instance_id])

    ssm = boto3.client("ssm", region_name=config.cloud_provider_config.AWS_REGION)
    for _ in range(CONNECT_ATTEMPTS):
        if ssm.get_connection_status(Target=instance_id)["Status"] == "connected":
            typer.echo("Bastion is ready")
            return
        time.sleep(CONNECT_WAIT_SECONDS)
    raise RuntimeError("The bastion started but didn't connect in time")


def stop_bastion(config: HexrepoConfig, env: str) -> None:
    compute_manager = AWSEc2Manager(config.cloud_provider_config)
    instance = find_bastion(compute_manager, env)
    instance_id: str = instance["InstanceId"]
    if instance["State"]["Name"] == "pending":
        # A deploy cancelled just after the start must not leave it running
        waiter = compute_manager.client.get_waiter("instance_running")
        waiter.wait(InstanceIds=[instance_id])
    compute_manager.stop_instances(instance_ids=[instance_id])
    typer.echo("Bastion is stopping")


def bastion_ssh_tunnel(
    config: HexrepoConfig, env: str, project: str, background_task: bool = False
) -> Optional[Any]:
    if config.cloud_provider == "aws":
        compute_manager: AWSEc2Manager = AWSEc2Manager(config.cloud_provider_config)
        rds_manageer: AWSRDSManager = AWSRDSManager(config.cloud_provider_config)
        instance_ids: List[str] = compute_manager.get_instances_ids(
            state="running", tags={"Type": "bastion", "Environment": env}
        )
        rds_host: str = rds_manageer.get_rds_host(
            tags={
                "Project": project,
                "Environment": env,
                # ReadWrite is the master db
                "ReadWrite": "ReadWrite",
            }
        )

        if not instance_ids:
            typer.echo("No bastion instance found")
            raise typer.Abort("No bastion instance found")
        if len(instance_ids) > 1:
            typer.echo("Multiple bastion instances found")
            raise typer.Abort("Multiple bastion instances found")

        bastion_command: str = f"""
            aws ssm start-session \
            --target {instance_ids[0]} \
            --document-name AWS-StartPortForwardingSessionToRemoteHost \
            --parameters '{{"portNumber":["5432"],"localPortNumber":["5432"], "host":["{rds_host}"]}}'
        """
        if background_task:
            return subprocess.Popen(bastion_command, shell=True, preexec_fn=os.setsid)
        else:
            run_system_command(bastion_command)


@contextmanager
def managed_bastion_ssh(config: HexrepoConfig, env: str, project: str):
    typer.echo("Starting ssh tunnel to bastion")
    try:
        bastion_process = bastion_ssh_tunnel(config, env, project, background_task=True)
    except Exception as e:
        typer.echo(f"Failed to start ssh tunnel to bastion: {e}")
        raise e
    try:
        yield bastion_process
    finally:
        typer.echo("Shutting down ssh tunnel to bastion")
        os.killpg(os.getpgid(bastion_process.pid), signal.SIGTERM)
        print("Shut down ssh tunnel to bastion")


def db_exists(
    config: HexrepoConfig,
    project: str,
    env: str,
) -> bool:
    rds_manageer: AWSRDSManager = AWSRDSManager(config.cloud_provider_config)
    try:
        rds_manageer.get_rds_host(
            tags={
                "Project": project,
                "Environment": env,
                # ReadWrite is the master db
                "ReadWrite": "ReadWrite",
            }
        )
    except IndexError:
        return False
    return True

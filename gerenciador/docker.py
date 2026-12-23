"""O mínimo da API do Docker: nomes dos contêineres, parar e ligar."""

from __future__ import annotations

import http.client
import json
import os
import socket
from dataclasses import dataclass


class DockerError(Exception):
    """A mensagem já está pronta para aparecer na tela."""


@dataclass(frozen=True, slots=True)
class ContainerInfo:
    name: str
    project: str
    image: str


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: str, timeout: float):
        super().__init__("docker", timeout=timeout)
        self._path = path

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


def _socket_path() -> str:
    host = os.environ.get("DOCKER_HOST", "")
    if host.startswith("unix://"):
        return host.removeprefix("unix://")
    rootless = f"{os.environ.get('XDG_RUNTIME_DIR', '')}/docker.sock"
    return rootless if os.path.exists(rootless) else "/var/run/docker.sock"


def _request(method: str, path: str, timeout: float = 3) -> bytes:
    connection = _UnixConnection(_socket_path(), timeout)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        body = response.read()
    except PermissionError:
        raise DockerError("Seu usuário não tem acesso ao Docker.") from None
    except (FileNotFoundError, ConnectionRefusedError):
        raise DockerError("O serviço do Docker não está respondendo.") from None
    except (OSError, http.client.HTTPException) as error:
        raise DockerError(f"O Docker não respondeu: {error}") from None
    finally:
        connection.close()
    # 304: já estava no estado pedido.
    if response.status >= 400:
        try:
            detail = json.loads(body)["message"]
        except (ValueError, KeyError, TypeError):
            detail = response.reason
        raise DockerError(f"O Docker recusou: {detail}")
    return body


def running() -> dict[str, ContainerInfo]:
    found = {}
    for item in json.loads(_request("GET", "/containers/json")):
        labels = item.get("Labels") or {}
        names = item.get("Names") or [item["Id"][:12]]
        found[item["Id"]] = ContainerInfo(
            name=names[0].lstrip("/"),
            project=labels.get("com.docker.compose.project", ""),
            image=item.get("Image", ""),
        )
    return found


def stop(id: str) -> None:
    # O Docker espera 10 s antes de forçar; a resposta só vem depois disso.
    _request("POST", f"/containers/{id}/stop", timeout=30)


def kill(id: str) -> None:
    _request("POST", f"/containers/{id}/kill")


def start(id: str) -> None:
    _request("POST", f"/containers/{id}/start", timeout=30)

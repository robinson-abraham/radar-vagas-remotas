"""Coleta vagas remotas e envia um resumo ao Discord."""

import argparse
from dataclasses import dataclass
from datetime import datetime
from http.client import HTTPException
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
DEFAULT_KEYWORDS = (
    "network,networks,networking,infraestrutura,infrastructure,devops,sysadmin,"
    "systems administrator,service desk,help desk,it support,suporte técnico"
)
ELIGIBLE_REGIONS = {
    "br", "brasil", "brazil", "brazil only", "worldwide", "global",
    "remote worldwide", "worldwide remote", "anywhere", "latam",
    "latin america", "america latina", "south america", "america do sul",
}
EXCLUSION = re.compile(r"\b(except|excluding|exclude|excludes|without|exceto|excepto|excluindo)\b")
USER_AGENT = "RadarVagasRemotas/1.0"
log = logging.getLogger("radar")


class RadarError(Exception):
    """Erro que pode ser mostrado sem revelar a URL secreta do webhook."""


@dataclass(frozen=True)
class Job:
    id: int
    title: str
    company: str
    location: str
    url: str
    publication_date: str


def normalize(value):
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", without_accents).split())


def location_allows_brazil(location):
    if EXCLUSION.search(normalize(location)):
        return False
    regions = re.split(r"[,;/|]+", location)
    return any(normalize(region) in ELIGIBLE_REGIONS for region in regions)


def read_settings(env_file):
    values = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            if not separator or not key.strip():
                raise RadarError("Linha inválida no .env. Use NOME=valor.")
            value = value.strip()
            if len(value) >= 2 and value[0] in "'\"" and value[0] == value[-1]:
                value = value[1:-1]
            values[key.strip()] = value
    return values | os.environ


def read_json_bytes(body, service):
    try:
        return json.loads(body)
    except (UnicodeError, ValueError):
        raise RadarError(f"{service} devolveu JSON inválido.") from None


def request_json(request, service, *, attempts=1):
    for attempt in range(attempts):
        try:
            with urlopen(request, timeout=10) as response:
                return read_json_bytes(response.read(), service)
        except HTTPError as error:
            retryable = error.code == 429 or 500 <= error.code <= 599
            detail = f"HTTP {error.code}"
            error.close()
        except (URLError, OSError, HTTPException):
            retryable = True
            detail = "falha de conexão ou timeout"
        if not retryable or attempt == attempts - 1:
            raise RadarError(f"{service}: {detail}.")
        delay = 2 ** attempt
        log.warning("%s: %s. Nova tentativa em %s s.", service, detail, delay)
        time.sleep(delay)


def fetch_jobs():
    request = Request(REMOTIVE_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    return request_json(request, "Remotive", attempts=3)


def parse_jobs(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise RadarError("A resposta precisa conter uma lista 'jobs'.")

    jobs = []
    seen = set()
    for entry in payload["jobs"]:
        if not isinstance(entry, dict):
            continue
        job_id = entry.get("id")
        fields = [entry.get(key) for key in (
            "title", "company_name", "candidate_required_location", "url", "publication_date",
        )]
        if type(job_id) is not int or job_id <= 0 or job_id in seen:
            continue
        if not all(isinstance(field, str) and field.strip() for field in fields):
            continue
        title, company, location, url, published = (field.strip() for field in fields)
        try:
            link = urlsplit(url)
            date_sort_value = datetime.fromisoformat(published).isoformat()
        except ValueError:
            continue
        if (link.scheme != "https" or link.netloc not in {"remotive.com", "www.remotive.com"}
                or not link.path.startswith("/remote-jobs/") or len(url) > 512):
            continue
        seen.add(job_id)
        jobs.append(Job(job_id, title, company, location, url, date_sort_value))
    return jobs


def filter_jobs(jobs, keywords):
    terms = [normalize(term) for term in keywords.split(",")]
    terms = [term for term in terms if term]
    if not terms:
        raise RadarError("Informe pelo menos uma palavra-chave em JOB_KEYWORDS.")
    selected = []
    for job in jobs:
        title = f" {normalize(job.title)} "
        if location_allows_brazil(job.location) and any(f" {term} " in title for term in terms):
            selected.append(job)
    return sorted(selected, key=lambda job: (job.publication_date, job.id), reverse=True)


def webhook_endpoint(value):
    try:
        url = urlsplit(value)
    except ValueError:
        raise RadarError("DISCORD_WEBHOOK_URL inválida.") from None
    path = r"/api(?:/v[0-9]+)?/webhooks/[0-9]+/[A-Za-z0-9_.-]+"
    if (url.scheme != "https" or url.netloc != "discord.com" or url.query or url.fragment
            or not re.fullmatch(path, url.path)):
        raise RadarError("Configure DISCORD_WEBHOOK_URL com o endereço oficial do webhook.")
    return f"https://discord.com{url.path}?wait=true"


def discord_payload(jobs):
    embeds = []
    for job in jobs:
        embeds.append({
            "title": job.title[:150],
            "url": job.url,
            "fields": [
                {"name": "Empresa", "value": job.company[:120], "inline": True},
                {"name": "Região", "value": job.location[:160], "inline": True},
            ],
            "footer": {"text": "Fonte: Remotive"},
        })
    return {
        "content": f"🔎 **Radar de Vagas Remotas** · {len(jobs)} vaga(s) nova(s)",
        "embeds": embeds,
        "allowed_mentions": {"parse": []},
    }


def send_to_discord(endpoint, jobs):
    body = json.dumps(discord_payload(jobs), ensure_ascii=False).encode("utf-8")
    request = Request(endpoint, data=body, headers={
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }, method="POST")
    # A confirmação pode se perder após a publicação. Evite repetir o POST imediatamente.
    response = request_json(request, "Discord")
    if not isinstance(response, dict) or not isinstance(response.get("id"), str):
        raise RadarError("O Discord não confirmou a criação da mensagem.")
    return response["id"]


def already_sent(database, jobs):
    return [
        job for job in jobs
        if database.execute("SELECT 1 FROM sent_jobs WHERE job_id = ?", (job.id,)).fetchone() is None
    ]


def publish(jobs, state_path, endpoint, limit):
    state_path.parent.mkdir(parents=True, exist_ok=True)
    database = sqlite3.connect(state_path, timeout=20)
    try:
        database.execute("CREATE TABLE IF NOT EXISTS sent_jobs (job_id INTEGER PRIMARY KEY)")
        # O bloqueio evita que duas execuções locais enviem os mesmos IDs.
        with database:
            database.execute("BEGIN IMMEDIATE")
            pending = already_sent(database, jobs)[:limit]
            if not pending:
                log.info("Nenhuma vaga inédita para enviar.")
                return 0
            message_id = send_to_discord(endpoint, pending)
            database.executemany(
                "INSERT INTO sent_jobs (job_id) VALUES (?)", ((job.id,) for job in pending)
            )
        log.info("Discord confirmou %s vaga(s). ID da mensagem: %s.", len(pending), message_id)
        return len(pending)
    finally:
        database.close()


def configure_logging(log_path):
    handlers = [logging.StreamHandler()] if sys.stderr is not None else []
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(
            log_path, maxBytes=128 * 1024, backupCount=2, encoding="utf-8"
        ))
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", action="store_true", help="mostra os resultados no terminal")
    parser.add_argument("--input", type=Path, help="lê um JSON local para prévia ou demonstração")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--state", type=Path, default=ROOT / "data" / "sent.sqlite3")
    parser.add_argument("--log-file", type=Path)
    args = parser.parse_args()

    try:
        configure_logging(args.log_file)
        settings = read_settings(args.env_file)
        try:
            limit = int(settings.get("MAX_JOBS", "5"))
        except ValueError:
            raise RadarError("MAX_JOBS deve ser um inteiro de 1 a 5.") from None
        if not 1 <= limit <= 5:
            raise RadarError("MAX_JOBS deve ser um inteiro de 1 a 5.")
        endpoint = None if args.preview else webhook_endpoint(settings.get("DISCORD_WEBHOOK_URL", ""))
        if args.input:
            payload = read_json_bytes(args.input.read_bytes(), "Arquivo de entrada")
        else:
            payload = fetch_jobs()
        jobs = parse_jobs(payload)
        selected = filter_jobs(jobs, settings.get("JOB_KEYWORDS", DEFAULT_KEYWORDS))
        log.info("Lote processado: %s vaga(s) válida(s), %s compatível(is).", len(jobs), len(selected))
        if args.input and isinstance(payload, dict) and payload.get("demo") and not args.preview:
            raise RadarError("O arquivo de exemplo contém dados fictícios e só pode ser usado em prévia.")
        if args.preview:
            for job in selected[:limit]:
                print(f"{job.title} | {job.company} | {job.location} | Fonte: Remotive — {job.url}")
        elif selected:
            publish(selected, args.state, endpoint, limit)
        return 0
    except (RadarError, OSError, UnicodeError, sqlite3.Error) as error:
        log.error("%s", error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

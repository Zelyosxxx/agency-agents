#!/usr/bin/env python3
"""Indeed Job Application Agent — Main entry point.

Searches Indeed for hospitality jobs, generates personalized cover letters,
and optionally auto-applies using browser automation.

Usage:
    # Search only — find jobs and generate cover letters
    python main.py search

    # Apply — search, generate cover letters, then apply via browser
    python main.py apply

    # Report — show session statistics
    python main.py report

Environment variables:
    ANTHROPIC_API_KEY   — Required for cover letter generation
    INDEED_EMAIL        — Indeed login email (for auto-apply)
    INDEED_PASSWORD     — Indeed login password (for auto-apply)
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

import yaml
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from cover_letter import extract_cv_text, generate_cover_letter
from db import (
    get_applied_jobs,
    get_pending_jobs,
    get_ready_jobs,
    get_session_stats,
    init_db,
    job_already_applied,
    mark_applied,
    mark_failed,
    mark_pending_review,
    save_job,
    update_cover_letter,
)
from job_search import parse_job_details, parse_search_results

load_dotenv()

console = Console()
logger = logging.getLogger("indeed-agent")


def load_config(path: str = "config.yaml") -> dict:
    config_path = Path(__file__).parent / path
    with open(config_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


async def search_jobs_indeed(keyword: str, config: dict) -> list[dict]:
    """Search Indeed using the Indeed MCP tool or fallback to browser-use scraping."""
    from browser_use import Agent, Browser, BrowserConfig
    from langchain_anthropic import ChatAnthropic

    search_config = config["search"]
    location = search_config["location"]
    country = search_config.get("country_code", "FR")

    task = f"""Va sur indeed.com ({country.lower()}.indeed.com si le pays n'est pas US, sinon indeed.com).
Recherche des emplois avec:
- Mots-clés: {keyword}
- Lieu: {location}
- Type de contrat: {search_config.get('job_type', 'fulltime')}

Pour chaque offre trouvée (maximum {search_config.get('max_results_per_keyword', 20)}), extrais:
- Titre du poste
- Nom de l'entreprise
- Lieu
- Salaire (si affiché)
- URL de l'offre
- URL de candidature

Formate les résultats en JSON array avec les clés: title, company, location, salary, job_url, apply_url"""

    llm = ChatAnthropic(model_name="claude-sonnet-4-6", timeout=120)
    browser = Browser(config=BrowserConfig(headless=True))
    agent = Agent(task=task, llm=llm, browser=browser, max_actions_per_step=5)

    try:
        result = await agent.run(max_steps=20)
        raw = result.final_result() if result else ""

        if raw:
            import json
            try:
                jobs = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(jobs, list):
                    for job in jobs:
                        job.setdefault("job_id", job.get("job_url", keyword + str(jobs.index(job))))
                    return jobs
            except (json.JSONDecodeError, TypeError):
                return parse_search_results(str(raw))
        return []
    except Exception as e:
        logger.error(f"Search failed for '{keyword}': {e}")
        return []
    finally:
        await browser.close()


async def phase_search(config: dict) -> int:
    """Phase 1: Search Indeed for jobs and store them."""
    console.print("\n[bold cyan]PHASE 1: RECHERCHE D'EMPLOIS SUR INDEED[/bold cyan]\n")

    search_config = config["search"]
    keywords = search_config["keywords"]
    exclude_companies = [c.lower() for c in search_config.get("exclude_companies", [])]
    exclude_title_keywords = [k.lower() for k in search_config.get("exclude_keywords_in_title", [])]

    total_found = 0
    total_new = 0

    for keyword in keywords:
        console.print(f"  [yellow]Recherche:[/yellow] '{keyword}'...")

        jobs = await search_jobs_indeed(keyword, config)
        console.print(f"  [green]→ {len(jobs)} offres trouvées[/green]")

        for job in jobs:
            if any(exc in job.get("company", "").lower() for exc in exclude_companies):
                continue
            if any(exc in job.get("title", "").lower() for exc in exclude_title_keywords):
                continue

            job_id = job.get("job_id", "")
            if not job_id:
                continue

            if config["application"].get("skip_if_already_applied", True):
                if await job_already_applied(job_id):
                    continue

            await save_job(job)
            total_new += 1

        total_found += len(jobs)

    console.print(f"\n  [bold green]Total: {total_found} offres trouvées, {total_new} nouvelles enregistrées[/bold green]")
    return total_new


async def phase_cover_letters(config: dict) -> int:
    """Phase 2: Generate personalized cover letters for pending jobs."""
    console.print("\n[bold cyan]PHASE 2: GÉNÉRATION DES LETTRES DE MOTIVATION[/bold cyan]\n")

    cv_path = config["candidate"].get("cv_path", "./cv.pdf")
    cv_text = extract_cv_text(cv_path)

    if not cv_text.strip():
        console.print("[bold red]ERREUR: Impossible de lire le CV. Vérifiez le chemin dans config.yaml[/bold red]")
        return 0

    console.print(f"  [dim]CV chargé: {len(cv_text)} caractères[/dim]")

    pending = await get_pending_jobs()
    console.print(f"  [yellow]{len(pending)} offres en attente de lettre de motivation[/yellow]\n")

    generated = 0
    for i, job in enumerate(pending):
        console.print(
            f"  [{i + 1}/{len(pending)}] {job['title']} — {job['company']}"
        )

        try:
            letter = await generate_cover_letter(job, cv_text, config)
            await update_cover_letter(job["job_id"], letter)
            generated += 1
            console.print(f"    [green]✓ Lettre générée ({len(letter.split())} mots)[/green]")
        except Exception as e:
            logger.error(f"Cover letter generation failed: {e}")
            console.print(f"    [red]✗ Erreur: {e}[/red]")
            await mark_failed(job["job_id"], str(e))

    console.print(f"\n  [bold green]{generated} lettres de motivation générées[/bold green]")
    return generated


async def phase_apply(config: dict) -> int:
    """Phase 3: Apply to jobs using browser automation."""
    console.print("\n[bold cyan]PHASE 3: CANDIDATURES AUTOMATIQUES[/bold cyan]\n")

    from browser_apply import apply_to_job

    ready_jobs = await get_ready_jobs()
    max_apps = config["application"].get("max_applications_per_session", 50)
    auto_submit = config["application"].get("auto_submit", False)
    delay = config["application"].get("delay_between_applications_sec", 30)

    jobs_to_apply = ready_jobs[:max_apps]
    console.print(f"  [yellow]{len(jobs_to_apply)} candidatures à envoyer[/yellow]")

    if not auto_submit:
        console.print("  [bold yellow]Mode revue: les formulaires seront remplis mais PAS soumis[/bold yellow]")

    applied = 0
    for i, job in enumerate(jobs_to_apply):
        console.print(
            f"\n  [{i + 1}/{len(jobs_to_apply)}] {job['title']} — {job['company']}"
        )

        try:
            result = await apply_to_job(
                job=job,
                candidate=config["candidate"],
                cover_letter=job.get("cover_letter", ""),
                auto_submit=auto_submit,
                headless=False,
            )

            if result["success"]:
                if auto_submit:
                    await mark_applied(job["job_id"])
                    console.print(f"    [green]✓ Candidature envoyée[/green]")
                else:
                    await mark_pending_review(job["job_id"])
                    console.print(f"    [yellow]⏸ Formulaire rempli — en attente de revue[/yellow]")
                applied += 1
            else:
                await mark_failed(job["job_id"], result["message"])
                console.print(f"    [red]✗ Échec: {result['message']}[/red]")

        except Exception as e:
            await mark_failed(job["job_id"], str(e))
            console.print(f"    [red]✗ Erreur: {e}[/red]")

        if i < len(jobs_to_apply) - 1:
            console.print(f"    [dim]Pause de {delay}s...[/dim]")
            await asyncio.sleep(delay)

    console.print(f"\n  [bold green]{applied} candidatures traitées[/bold green]")
    return applied


async def show_report():
    """Show session statistics and recent applications."""
    stats = await get_session_stats()

    console.print("\n[bold cyan]RAPPORT DE SESSION[/bold cyan]")
    console.print("━" * 50)

    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column("Metric", style="bold")
    table.add_column("Value", justify="right")

    table.add_row("Total offres collectées", str(stats["total"]))
    table.add_row("En attente de lettre", str(stats["pending"]))
    table.add_row("Prêtes à postuler", str(stats["ready"]))
    table.add_row("Candidatures envoyées", str(stats["applied"]))
    table.add_row("En attente de revue", str(stats["pending_review"]))
    table.add_row("Échecs", str(stats["failed"]))
    console.print(table)

    applied = await get_applied_jobs()
    if applied:
        console.print("\n[bold]Dernières candidatures:[/bold]\n")
        for job in applied[:10]:
            console.print(
                f"  [green]✓[/green] {job['title']} — {job['company']} "
                f"({job.get('location', 'N/A')}) — {job.get('applied_at', '')}"
            )


async def main():
    parser = argparse.ArgumentParser(description="Indeed Job Application Agent")
    parser.add_argument(
        "command",
        choices=["search", "apply", "report", "full"],
        help="search: find jobs + generate cover letters | apply: auto-apply | report: show stats | full: search + apply",
    )
    parser.add_argument("--config", default="config.yaml", help="Path to config file")
    parser.add_argument("--headless", action="store_true", help="Run browser in headless mode")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    await init_db()
    config = load_config(args.config)

    console.print("[bold magenta]🍽️  INDEED JOB APPLICATION AGENT[/bold magenta]")
    console.print("━" * 50)

    if args.command == "search":
        await phase_search(config)
        await phase_cover_letters(config)
        await show_report()

    elif args.command == "apply":
        await phase_apply(config)
        await show_report()

    elif args.command == "full":
        await phase_search(config)
        await phase_cover_letters(config)
        await phase_apply(config)
        await show_report()

    elif args.command == "report":
        await show_report()


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
import logging
from pathlib import Path

from browser_use import Agent, Browser, BrowserConfig
from langchain_anthropic import ChatAnthropic

logger = logging.getLogger(__name__)


def _build_apply_task(job: dict, candidate: dict, cover_letter: str) -> str:
    cv_path = Path(candidate.get("cv_path", "./cv.pdf")).resolve()

    return f"""Tu dois postuler à cette offre d'emploi sur Indeed. Voici les étapes:

1. Va sur cette URL: {job.get('apply_url', job.get('job_url', ''))}

2. Si une page de connexion Indeed apparaît, connecte-toi avec:
   - Email: utilise la variable d'environnement INDEED_EMAIL
   - Mot de passe: utilise la variable d'environnement INDEED_PASSWORD

3. Clique sur le bouton "Postuler" / "Apply" / "Apply now" / "Postuler maintenant"

4. Remplis le formulaire de candidature avec ces informations:
   - Prénom: {candidate.get('first_name', '')}
   - Nom: {candidate.get('last_name', '')}
   - Email: {candidate.get('email', '')}
   - Téléphone: {candidate.get('phone', '')}

5. Si on te demande d'uploader un CV, uploade le fichier: {cv_path}

6. Si il y a un champ pour la lettre de motivation / cover letter / message au recruteur, colle cette lettre:
---
{cover_letter}
---

7. Si il y a des questions supplémentaires sur le formulaire:
   - Années d'expérience: {candidate.get('years_experience', '')}
   - Langues: {', '.join(candidate.get('languages', []))}
   - Pour toute autre question, réponds de manière professionnelle et honnête basé sur le profil du candidat.

8. IMPORTANT: NE clique PAS sur le bouton final de soumission. Arrête-toi juste avant la soumission et confirme que tout est bien rempli.

Poste: {job.get('title', '')}
Entreprise: {job.get('company', '')}
Lieu: {job.get('location', '')}"""


async def apply_to_job(
    job: dict,
    candidate: dict,
    cover_letter: str,
    auto_submit: bool = False,
    headless: bool = True,
) -> dict:
    """Use browser-use to navigate Indeed and fill the application form.

    Returns a dict with keys: success (bool), message (str).
    """
    task = _build_apply_task(job, candidate, cover_letter)

    if auto_submit:
        task += "\n\n9. Clique sur le bouton de soumission finale pour envoyer la candidature."

    llm = ChatAnthropic(model_name="claude-sonnet-4-6", timeout=120)

    browser = Browser(
        config=BrowserConfig(headless=headless)
    )

    agent = Agent(
        task=task,
        llm=llm,
        browser=browser,
        max_actions_per_step=5,
    )

    try:
        result = await agent.run(max_steps=30)

        final_result = result.final_result() if result else None
        success = final_result is not None and "error" not in str(final_result).lower()

        return {
            "success": success,
            "message": str(final_result) if final_result else "Application process completed",
        }
    except Exception as e:
        logger.error(f"Browser automation failed for {job.get('title', '')}: {e}")
        return {
            "success": False,
            "message": str(e),
        }
    finally:
        await browser.close()


async def apply_batch(
    jobs: list[dict],
    candidate: dict,
    auto_submit: bool = False,
    delay_seconds: int = 30,
    headless: bool = True,
) -> list[dict]:
    """Apply to multiple jobs sequentially with delays between applications."""
    results = []

    for i, job in enumerate(jobs):
        logger.info(
            f"[{i + 1}/{len(jobs)}] Applying to: {job.get('title', '')} at {job.get('company', '')}"
        )

        cover_letter = job.get("cover_letter", "")
        if not cover_letter:
            logger.warning(f"No cover letter for job {job.get('job_id', '')} — skipping")
            results.append({"job_id": job.get("job_id", ""), "success": False, "message": "No cover letter"})
            continue

        result = await apply_to_job(
            job=job,
            candidate=candidate,
            cover_letter=cover_letter,
            auto_submit=auto_submit,
            headless=headless,
        )
        result["job_id"] = job.get("job_id", "")
        results.append(result)

        if i < len(jobs) - 1:
            logger.info(f"Waiting {delay_seconds}s before next application...")
            await asyncio.sleep(delay_seconds)

    return results

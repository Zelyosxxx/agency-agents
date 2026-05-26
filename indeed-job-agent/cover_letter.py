import anthropic
import pdfplumber
from pathlib import Path


def extract_cv_text(cv_path: str) -> str:
    path = Path(cv_path)
    if path.suffix.lower() == ".pdf":
        with pdfplumber.open(path) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    return path.read_text(encoding="utf-8")


def _determine_tone(title: str, company: str, description: str) -> str:
    title_lower = title.lower()
    desc_lower = description.lower()

    fine_dining_signals = [
        "étoilé", "gastronomique", "palace", "luxury", "5 étoiles",
        "fine dining", "michelin", "grand restaurant",
    ]
    bar_signals = [
        "bar", "barman", "cocktail", "mixolog", "pub", "lounge",
        "rooftop", "nightclub",
    ]
    hotel_signals = [
        "hôtel", "hotel", "resort", "palace", "maître d",
        "concierge", "réception",
    ]

    for signal in fine_dining_signals:
        if signal in title_lower or signal in desc_lower:
            return "formel et élégant"
    for signal in bar_signals:
        if signal in title_lower or signal in desc_lower:
            return "dynamique et personnalisé"
    for signal in hotel_signals:
        if signal in title_lower or signal in desc_lower:
            return "professionnel et raffiné"

    return "professionnel et chaleureux"


async def generate_cover_letter(
    job: dict,
    cv_text: str,
    config: dict,
) -> str:
    client = anthropic.AsyncAnthropic()

    cl_config = config.get("cover_letter", {})
    candidate = config.get("candidate", {})
    model = cl_config.get("model", "claude-sonnet-4-6")
    language = cl_config.get("language", "fr")
    max_words = cl_config.get("max_length_words", 350)
    skills = cl_config.get("highlight_skills", [])
    tone = _determine_tone(
        job.get("title", ""),
        job.get("company", ""),
        job.get("description", ""),
    )

    lang_instruction = (
        "Rédige la lettre entièrement en français."
        if language == "fr"
        else "Write the letter entirely in English."
    )

    prompt = f"""Tu es un expert en rédaction de lettres de motivation pour le secteur de la restauration et de l'hôtellerie.

CANDIDAT:
- Nom: {candidate.get('first_name', '')} {candidate.get('last_name', '')}
- Années d'expérience: {candidate.get('years_experience', 'non précisé')}
- Langues: {', '.join(candidate.get('languages', []))}
- Compétences clés à mettre en avant: {', '.join(skills)}

CV DU CANDIDAT:
{cv_text}

OFFRE D'EMPLOI:
- Poste: {job.get('title', '')}
- Entreprise: {job.get('company', '')}
- Lieu: {job.get('location', '')}
- Salaire: {job.get('salary', 'Non précisé')}
- Description complète:
{job.get('description', '')}

INSTRUCTIONS:
1. {lang_instruction}
2. Ton: {tone}
3. Maximum {max_words} mots.
4. La lettre DOIT être unique et faire référence à des éléments SPÉCIFIQUES de l'offre d'emploi (nom de l'entreprise, missions mentionnées, valeurs, etc.).
5. Mets en correspondance les compétences du CV avec les exigences du poste.
6. NE JAMAIS inventer d'expérience ou de compétence absente du CV.
7. Structure: accroche percutante → expérience pertinente → motivation spécifique → conclusion avec appel à l'action.
8. Ne PAS inclure les coordonnées ni la date — seulement le corps de la lettre.
9. Sois naturel, évite les formulations génériques et clichés ("je suis motivé", "dynamique et rigoureux").
10. Adapte le niveau de formalité au type d'établissement."""

    response = await client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}],
    )

    return response.content[0].text

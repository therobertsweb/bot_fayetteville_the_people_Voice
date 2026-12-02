"""A hard cutoff on disappearance dates, independent of model instructions."""
from datetime import datetime, timezone


def exclusion_reason(article, config, today=None):
    today = today or datetime.now(timezone.utc).date()
    value = article.get('last_seen_date', '')
    if not value:
        return 'No hay fecha de desaparición verificable.'
    try:
        date = datetime.strptime(value, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return 'Fecha de desaparición inválida.'
    age = (today - date).days
    if age < 0:
        return 'La fecha de desaparición está en el futuro.'
    if age > config.get('max_case_age_days', 30):
        return f'Caso excluido: desaparición hace {age} días; límite {config.get("max_case_age_days", 30)} días.'
    return None

"""Montenegrin exercise names for the admin (same titles as the app, src/i18n/content/exercises.me.ts)."""

NAMES = {
    "stroop": "Stroop izazov",
    "visual-search": "Vizuelna pretraga",
    "sustained-attention": "Održana pažnja",
    "memory-grid": "Memorijska mreža",
    "n-back": "N-back",
    "sequence-recall": "Pamćenje niza",
    "go-no-go": "Go / No-Go",
    "task-switching": "Promjena zadatka",
    "flanker": "Flanker",
    "symbol-matching": "Uparivanje simbola",
    "rule-shift": "Promjena pravila",
    "pattern-recognition": "Prepoznavanje obrazaca",
}


def name(exercise_id: str) -> str:
    return NAMES.get(exercise_id, exercise_id)

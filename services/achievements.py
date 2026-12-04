"""Достижения и уровень пользователя по его активности.

Считаются на лету из статистики (лайки + отзывы), отдельного хранилища
не нужно: как только пользователь лайкает артиста или оставляет отзыв,
его уровень и набор значков пересчитываются.
"""

# Порог опыта (лайк или отзыв = 1 очко) для каждого уровня
LEVELS = [
    (0, "Новичок"),
    (3, "Слушатель"),
    (8, "Меломан"),
    (15, "Знаток"),
    (30, "Эксперт"),
    (50, "Гуру музыки"),
]

# Значки: (поле, порог, название, иконка Silk, описание)
BADGES = [
    ("likes", 1, "Первая коллекция", "cd", "Добавил первого артиста или трек"),
    ("likes", 10, "Коллекционер", "joystick", "10 объектов в коллекции"),
    ("likes", 25, "Фонотека", "computer", "25 объектов в коллекции"),
    ("comments", 1, "Первый отзыв", "information", "Оставил первый отзыв"),
    ("comments", 5, "Критик", "lightbulb", "5 отзывов к артистам и трекам"),
    ("comments", 15, "Рецензент", "wand", "15 отзывов"),
]


def level_for(points):
    name = LEVELS[0][1]
    for threshold, title in LEVELS:
        if points >= threshold:
            name = title
        else:
            break
    return name


def next_level(points):
    """Сколько очков осталось до следующего уровня и его название."""
    for threshold, title in LEVELS:
        if points < threshold:
            return {"left": threshold - points, "title": title}
    return None


def achievements(stats):
    points = int(stats.get("likes", 0)) + int(stats.get("comments", 0))
    earned = []
    for field, need, title, icon, desc in BADGES:
        if int(stats.get(field, 0)) >= need:
            earned.append({"title": title, "icon": icon, "desc": desc})
    return {
        "points": points,
        "level": level_for(points),
        "next": next_level(points),
        "badges": earned,
        "total_badges": len(BADGES),
    }

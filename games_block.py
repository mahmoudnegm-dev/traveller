# ============================================================
# TRAVEL GAMES - five games, one round a day, the same for everybody
# ============================================================

GAMES_COLLECTION = 'community_game_rounds'
GAME_POINTS_PER_CORRECT = 10
GAME_QUESTIONS_PER_ROUND = 5

GAME_BANK = {
    'guess_the_place': {
        'title': 'Guess the Place',
        'blurb': 'A clue about an Egyptian place. Pick which one it is.',
        'questions': [
            {'question': 'Four colossal statues of Ramses II guard my entrance, carved into a Nubian hillside.',
             'options': ['Abu Simbel', 'Karnak', 'Dendera', 'Edfu'], 'answer': 0},
            {'question': 'I am a temple complex on an island at Aswan, moved stone by stone to save me from the rising Nile.',
             'options': ['Kom Ombo', 'Philae', 'Esna', 'Abydos'], 'answer': 1},
            {'question': 'I am the largest of the three pyramids on the Giza plateau.',
             'options': ['Khafre', 'Menkaure', 'The Great Pyramid of Khufu', 'Saqqara'], 'answer': 2},
            {'question': 'I am a mortuary temple cut into the cliffs at Deir el-Bahari, built for a woman who ruled as pharaoh.',
             'options': ['Hatshepsut Temple', 'Luxor Temple', 'Ramesseum', 'Medinet Habu'], 'answer': 0},
            {'question': 'I am a chalk desert near Farafra, famous for mushroom-shaped rock formations.',
             'options': ['Black Desert', 'White Desert', 'Sinai Desert', 'Eastern Desert'], 'answer': 1},
            {'question': 'I am the mountain in Sinai where Moses is said to have received the tablets.',
             'options': ['Mount Catherine', 'Mount Sinai', 'Mount Serbal', 'Mount Tiran'], 'answer': 1},
            {'question': 'I am the lake held back by the Aswan High Dam.',
             'options': ['Lake Qarun', 'Lake Nasser', 'Lake Maryut', 'Lake Bardawil'], 'answer': 1},
            {'question': 'I am the city Egyptians call the bride of the Mediterranean.',
             'options': ['Port Said', 'Damietta', 'Alexandria', 'Marsa Matrouh'], 'answer': 2},
            {'question': 'I am the valley in Luxor where pharaohs of the New Kingdom were buried in secret tombs.',
             'options': ['Valley of the Kings', 'Valley of the Queens', 'Wadi Hammamat', 'Wadi El Natrun'], 'answer': 0},
            {'question': 'I am the temple in Luxor whose hypostyle hall holds 134 columns, dedicated to Amun-Re.',
             'options': ['Karnak', 'Luxor Temple', 'Dendera', 'Philae'], 'answer': 0}
        ]
    },
    'egypt_history': {
        'title': 'Egyptian History Trivia',
        'blurb': 'Questions about the people and moments that shaped Egypt.',
        'questions': [
            {'question': 'Which pharaoh built the Great Pyramid at Giza?',
             'options': ['Khufu', 'Khafre', 'Tutankhamun', 'Ramses II'], 'answer': 0},
            {'question': 'Which woman ruled Egypt as pharaoh and built a temple at Deir el-Bahari?',
             'options': ['Nefertiti', 'Hatshepsut', 'Cleopatra VII', 'Nefertari'], 'answer': 1},
            {'question': 'Which pharaoh moved the capital to Amarna and promoted the worship of the Aten?',
             'options': ['Akhenaten', 'Tutankhamun', 'Thutmose III', 'Seti I'], 'answer': 0},
            {'question': 'Who was the last ruler of the Ptolemaic Kingdom of Egypt?',
             'options': ['Cleopatra VII', 'Ptolemy XII', 'Arsinoe IV', 'Berenice IV'], 'answer': 0},
            {'question': 'Which Egyptian president nationalised the Suez Canal in 1956?',
             'options': ['Anwar Sadat', 'Gamal Abdel Nasser', 'Hosni Mubarak', 'Mohamed Naguib'], 'answer': 1},
            {'question': 'The Rosetta Stone was the key to reading which script?',
             'options': ['Cuneiform', 'Egyptian hieroglyphs', 'Linear B', 'Demotic Greek'], 'answer': 1},
            {'question': 'Who found the tomb of Tutankhamun in 1922?',
             'options': ['Howard Carter', 'Flinders Petrie', 'Giovanni Belzoni', 'Gaston Maspero'], 'answer': 0},
            {'question': 'Which battle did Napoleon fight near the pyramids in 1798?',
             'options': ['Battle of the Nile', 'Battle of the Pyramids', 'Battle of Abukir', 'Battle of Alexandria'], 'answer': 1},
            {'question': 'The Aswan High Dam was completed in which decade?',
             'options': ['1950s', '1960s', '1970s', '1980s'], 'answer': 2},
            {'question': 'Which ancient Egyptian god was associated with the afterlife and shown with a jackal head?',
             'options': ['Osiris', 'Anubis', 'Horus', 'Thoth'], 'answer': 1}
        ]
    },
    'tourism_knowledge': {
        'title': 'Tourism Knowledge Challenge',
        'blurb': 'Practical things a traveller in Egypt should know.',
        'questions': [
            {'question': 'What is the currency of Egypt?',
             'options': ['Egyptian pound', 'Egyptian dinar', 'Egyptian lira', 'Egyptian riyal'], 'answer': 0},
            {'question': 'Which sea lies to the north of Egypt?',
             'options': ['Red Sea', 'Mediterranean Sea', 'Black Sea', 'Arabian Sea'], 'answer': 1},
            {'question': 'What is the traditional Egyptian sailing boat called?',
             'options': ['Dhow', 'Felucca', 'Caique', 'Sambuk'], 'answer': 1},
            {'question': 'Which governorate is the Siwa Oasis in?',
             'options': ['Matrouh', 'Giza', 'New Valley', 'Beheira'], 'answer': 0},
            {'question': 'Which canal connects the Mediterranean Sea with the Red Sea?',
             'options': ['Suez Canal', 'Corinth Canal', 'Panama Canal', 'Kiel Canal'], 'answer': 0},
            {'question': 'Which Egyptian dish is made of rice, lentils and pasta with tomato sauce?',
             'options': ['Fattah', 'Koshari', 'Molokhia', 'Hawawshi'], 'answer': 1},
            {'question': 'Which Red Sea resort town is known for its diving and coral reefs?',
             'options': ['Hurghada', 'Marsa Matrouh', 'Ras El Bar', 'Ain Sokhna'], 'answer': 0},
            {'question': 'Which city do most travellers fly into to reach the Giza pyramids?',
             'options': ['Luxor', 'Aswan', 'Cairo', 'Alexandria'], 'answer': 2},
            {'question': 'What is the main language spoken in Egypt?',
             'options': ['Arabic', 'Turkish', 'Amazigh', 'Coptic'], 'answer': 0},
            {'question': 'Which desert covers most of the land west of the Nile in Egypt?',
             'options': ['Eastern Desert', 'Western Desert', 'Sinai Desert', 'Nubian Desert'], 'answer': 1}
        ]
    },
    'daily_puzzle': {
        'title': 'Daily Tourism Puzzle',
        'blurb': 'A short riddle about Egypt. One answer fits.',
        'questions': [
            {'question': 'I flow from south to north, and an entire civilisation grew on my banks. What am I?',
             'options': ['The Nile', 'The Suez Canal', 'Lake Nasser', 'The Red Sea'], 'answer': 0},
            {'question': 'I have the body of a lion and the head of a man, and I have guarded a plateau for thousands of years. What am I?',
             'options': ['The Sphinx', 'An obelisk', 'A colossus', 'A mastaba'], 'answer': 0},
            {'question': 'I am a stone tower that narrows to a point, and kings built me as a tomb. What am I?',
             'options': ['A minaret', 'A pyramid', 'A citadel', 'A lighthouse'], 'answer': 1},
            {'question': 'I am a boat with a tall triangular sail, and I have carried people on the Nile for centuries. What am I?',
             'options': ['A felucca', 'A ferry', 'A dahabiya', 'A tugboat'], 'answer': 0},
            {'question': 'I am a sea that Egypt borders to the east, and divers come from everywhere for my reefs. What am I?',
             'options': ['The Mediterranean', 'The Red Sea', 'The Arabian Gulf', 'The Aegean'], 'answer': 1},
            {'question': 'I am a lake held back by a great dam at Aswan. What am I?',
             'options': ['Lake Qarun', 'Lake Nasser', 'Lake Maryut', 'Lake Burullus'], 'answer': 1},
            {'question': 'I am a temple whose façade was carved out of a cliff, and four giant kings sit at my door. What am I?',
             'options': ['Abu Simbel', 'Karnak', 'Edfu', 'Kom Ombo'], 'answer': 0},
            {'question': 'I am a white chalk desert with mushroom-shaped rocks, near Farafra. What am I?',
             'options': ['The White Desert', 'The Black Desert', 'The Sinai', 'The Fayoum'], 'answer': 0}
        ]
    }
}


def game_round_questions(game, day):
    """
    The round for this game today: the same questions for everybody, and the
    same ones all day, taken from a bank that never runs dry because the
    window wraps around it.
    """
    bank = GAME_BANK[game]['questions']
    start = datetime.fromisoformat(day).toordinal() % len(bank)
    picked = []

    for step in range(GAME_QUESTIONS_PER_ROUND):
        picked.append(bank[(start + step) % len(bank)])

    return picked


def game_attempt(username, game, day):
    """This person's finished round for today, if they played it."""
    if not username:
        return None

    return mongo.db[GAMES_COLLECTION].find_one({
        "username": username,
        "game": game,
        "day": day
    })


@app.route(
    '/api/community/games',
    methods=['GET', 'OPTIONS']
)
def list_games():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()
        day = quiz_day()

        games = []

        for key in GAME_BANK:

            played = game_attempt(me, key, day)

            games.append({
                "key": key,
                "title": GAME_BANK[key]['title'],
                "blurb": GAME_BANK[key]['blurb'],
                "questions": GAME_QUESTIONS_PER_ROUND,
                "points_per_correct": GAME_POINTS_PER_CORRECT,
                "played": bool(played),
                "score": played.get('score') if played else None,
                "points": played.get('points') if played else None
            })

        return jsonify({
            "status": "success",
            "day": day,
            "games": games,
            "daily_quiz": {
                "key": "egypt_quiz",
                "title": "Egypt Quiz",
                "blurb": "One question a day about Egypt.",
                "questions": 1,
                "points_per_correct": QUIZ_POINTS,
                "played": bool(game_attempt(me, 'egypt_quiz', day) or
                               (me and mongo.db[QUIZ_ANSWERS_COLLECTION].find_one(
                                   {"username": me, "day": day})))
            }
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/games/<game>',
    methods=['GET', 'OPTIONS']
)
def get_game_round(game):

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        if game not in GAME_BANK:

            return jsonify({
                "status": "error",
                "message": "That game does not exist."
            }), 404

        me = actor_username()
        day = quiz_day()
        questions = game_round_questions(game, day)
        played = game_attempt(me, game, day)

        # The answers stay on the server until this person has played.
        shown = [
            {"question": question["question"], "options": list(question["options"])}
            for question in questions
        ]

        if played:
            for index, question in enumerate(questions):
                shown[index]["answer"] = question["answer"]

        return jsonify({
            "status": "success",
            "game": game,
            "title": GAME_BANK[game]['title'],
            "day": day,
            "points_per_correct": GAME_POINTS_PER_CORRECT,
            "questions": shown,
            "played": bool(played),
            "score": played.get('score') if played else None,
            "points": played.get('points') if played else None
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/games/<game>/answer',
    methods=['POST', 'OPTIONS']
)
def answer_game_round(game):

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        if game not in GAME_BANK:

            return jsonify({
                "status": "error",
                "message": "That game does not exist."
            }), 404

        data = request.get_json(silent=True) or {}
        answers = data.get('answers')

        if not isinstance(answers, list) or len(answers) != GAME_QUESTIONS_PER_ROUND:

            return jsonify({
                "status": "error",
                "message": "Send one answer for each question."
            }), 400

        day = quiz_day()
        questions = game_round_questions(game, day)

        picked = []

        for position, raw in enumerate(answers):

            if isinstance(raw, bool) or not isinstance(raw, int):

                return jsonify({
                    "status": "error",
                    "message": "Each answer is the number of an option."
                }), 400

            if raw < 0 or raw >= len(questions[position]["options"]):

                return jsonify({
                    "status": "error",
                    "message": "Each answer is the number of an option."
                }), 400

            picked.append(raw)

        if game_attempt(me, game, day):

            return jsonify({
                "status": "error",
                "message": "You already played this game today."
            }), 409

        score = sum(
            1 for position, choice in enumerate(picked)
            if choice == questions[position]["answer"]
        )

        points = score * GAME_POINTS_PER_CORRECT

        try:

            mongo.db[GAMES_COLLECTION].insert_one({
                "username": me,
                "game": game,
                "day": day,
                "answers": picked,
                "score": score,
                "total": GAME_QUESTIONS_PER_ROUND,
                "points": points,
                "created_at": utc_now()
            })

        except Exception:

            # A second write for the same person, game and day is the same
            # round: the unique index is the rule, not a check that can race.
            return jsonify({
                "status": "error",
                "message": "You already played this game today."
            }), 409

        return jsonify({
            "status": "success",
            "game": game,
            "score": score,
            "total": GAME_QUESTIONS_PER_ROUND,
            "points": points,
            "answers": [question["answer"] for question in questions],
            "choices": picked
        }), 201

    except Exception as e:

        return server_error(e)


# ============================================================
# CUPS - what a member has earned, read from the rows they own
# ============================================================

CUP_RULES = (
    ('first_points', 'First Steps', 'Earned your first community points.', 1),
    ('quiz_master', 'Quiz Master', 'Ten Egypt Quiz answers right.', 10),
    ('game_player', 'Game Player', 'Ten game rounds finished.', 10),
    ('storyteller', 'Storyteller', 'Ten posts published.', 10),
    ('good_neighbour', 'Good Neighbour', 'Ten comments written.', 10),
    ('competitor', 'Competitor', 'Five contest entries.', 5)
)


def _cups_for(row):
    """
    Cups come from the same counts the leaderboard already reads, so a cup
    can never say something the record does not.
    """
    counts = {
        'first_points': row.get('points', 0),
        'quiz_master': row.get('quizzes', 0),
        'game_player': row.get('games', 0),
        'storyteller': row.get('posts', 0),
        'good_neighbour': row.get('comments', 0),
        'competitor': row.get('contests', 0)
    }

    cups = []

    for key, title, blurb, threshold in CUP_RULES:

        count = counts.get(key, 0)

        cups.append({
            "key": key,
            "title": title,
            "blurb": blurb,
            "earned": count >= threshold,
            "progress": min(count, threshold),
            "target": threshold
        })

    return cups


def _row_for(username):
    """One member's leaderboard row, even when they have not scored yet."""
    for row in _leaderboard_scores():

        if row['username'] == username:
            return row

    return {
        "username": username,
        "posts": 0,
        "comments": 0,
        "contests": 0,
        "quizzes": 0,
        "games": 0,
        "points": 0,
        "rank": None
    }


@app.route(
    '/api/community/cups',
    methods=['GET', 'OPTIONS']
)
def my_cups():

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        me = actor_username()

        if not me:

            return jsonify({
                "status": "error",
                "message": "Sign in first."
            }), 401

        row = _row_for(me)

        return jsonify({
            "status": "success",
            "username": me,
            "points": row['points'],
            "rank": row['rank'],
            "cups": _cups_for(row)
        }), 200

    except Exception as e:

        return server_error(e)


@app.route(
    '/api/community/cups/<username>',
    methods=['GET', 'OPTIONS']
)
def member_cups(username):

    try:

        if request.method == 'OPTIONS':

            return ('', 204)

        row = _row_for(username)

        return jsonify({
            "status": "success",
            "username": username,
            "points": row['points'],
            "rank": row['rank'],
            "cups": _cups_for(row)
        }), 200

    except Exception as e:

        return server_error(e)



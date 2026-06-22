from __future__ import annotations

import random
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime


SURVEY_ITEMS = [
    "parks",
    "sports",
    "games",
    "TV",
    "reading",
    "domestic travel",
    "overseas travel",
    "staying at home",
    "movies",
    "walking",
    "jogging",
]

UNEXPECTED_TOPICS = [
    "recycling",
    "bank",
    "geography",
    "internet and technology",
    "public transportation",
    "housing",
    "holidays",
]

FLOW_QUESTION_TYPES = [
    "Description",
    "Habit",
    "Past Experience",
    "Unexpected Incident",
    "Role-play: Ask",
    "Role-play: Resolve",
    "Role-play: Similar Experience",
    "Comparison",
    "Current Issue",
]

FLOW_MEMORY_PARTS = ["WHAT", "FEELING", "WHY", "BODY1", "BODY2"]


def create_blank_starter(sentence: str) -> dict:
    import re
    words = sentence.split()
    if len(words) <= 3:
        return {"blank_text": sentence, "answer": "", "original": sentence}
    target_idx = max(range(len(words)), key=lambda i: len(re.sub(r"[^a-zA-Z]", "", words[i])))
    answer = re.sub(r"[^a-zA-Z]", "", words[target_idx])
    words[target_idx] = words[target_idx].replace(answer, "____")
    return {"blank_text": " ".join(words), "answer": answer, "original": sentence}


@dataclass
class AnswerRecord:
    q_num: int
    topic: str
    question_type: str
    question: str
    transcript: str
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class RescueEvent:
    q_num: int
    topic: str
    question_type: str
    question: str
    reason: str
    transcript_before: str
    practice_part: str = ""
    transcript_word_count: int = 0
    hint_text: str = ""
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class FillerEvent:
    q_num: int
    topic: str
    question_type: str
    question: str
    filler: str
    transcript_context: str
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class SilenceEvent:
    q_num: int
    topic: str
    question_type: str
    question: str
    silence_seconds: float
    transcript_before: str
    practice_part: str = ""
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class PracticeFeedbackRecord:
    q_num: int
    topic: str
    practice_part: str
    answer: str
    satisfied: bool
    reason: str
    feedback: str
    improvement: str
    level: int = 1
    quality_score: int = 0
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())


@dataclass
class OpicSession:
    id: str
    selected_survey: list[str]
    selected_unexpected: list[str]
    questions: list[str]
    mode: str = "mock_test"
    practice_parts: list[str] = field(default_factory=list)
    practice_level: int = 1
    level_score: int = 0
    q_num: int = 1
    records: list[AnswerRecord] = field(default_factory=list)
    rescue_events: list[RescueEvent] = field(default_factory=list)
    filler_events: list[FillerEvent] = field(default_factory=list)
    silence_events: list[SilenceEvent] = field(default_factory=list)
    practice_feedbacks: list[PracticeFeedbackRecord] = field(default_factory=list)
    sentence_builder_keys: list[str] = field(default_factory=list)
    sentence_builder_topics: list[str] = field(default_factory=list)
    sentence_builder_parts: list[str] = field(default_factory=list)
    sentence_builder_types: list[str] = field(default_factory=list)
    sentence_builder_answers: list[str] = field(default_factory=list)
    script_reading_script: str = ""
    report: dict | None = None
    blank_starters: list[dict] = field(default_factory=list)
    opic_sb_data: list[dict] = field(default_factory=list)
    opic_sb_current_sentence_index: int = 0

    @property
    def current_question(self) -> str:
        return self.questions[self.q_num - 1]

    @property
    def is_finished(self) -> bool:
        return self.q_num > len(self.questions)

    @property
    def current_practice_part(self) -> str:
        if not self.practice_parts or self.q_num > len(self.practice_parts):
            return ""
        return self.practice_parts[self.q_num - 1]


def get_question_info(session: OpicSession, q_num: int | None = None) -> tuple[str, str, bool]:
    q_num = q_num or session.q_num
    if session.mode == "opic_sentence_builder":
        q_num += 1
    if session.mode in ("sentence_builder", "sentence_builder_voice"):
        topic = session.selected_survey[0] if session.selected_survey else "General"
        return f"Sentence Builder: {sentence_builder_level_label(session.practice_level)}", topic, False
    if session.mode == "script_reading":
        return "Script Reading", session.selected_survey[0], False
    if session.mode in {"guided_practice", "practice_conversation", "natural_conversation"}:
        part = session.practice_parts[q_num - 1] if session.practice_parts and q_num <= len(session.practice_parts) else "Practice"
        label = {
            "guided_practice": "Guided",
            "practice_conversation": "Practice",
            "natural_conversation": "Natural",
        }.get(session.mode, "Practice")
        return f"{label}: {part}", session.selected_survey[0], False
    if q_num == 1:
        return "Self-Introduction", "Self-Intro", False
    if q_num in [2, 3, 4]:
        return ["Description", "Habit", "Past Experience"][q_num - 2], session.selected_survey[0], False
    if q_num in [5, 6, 7]:
        return ["Description", "Habit", "Past Experience"][q_num - 5], session.selected_survey[1], False
    if q_num in [8, 9, 10]:
        return ["Description", "Past Experience", "Unexpected Incident"][q_num - 8], session.selected_unexpected[0], True
    if q_num in [11, 12, 13]:
        return ["Role-play: Ask", "Role-play: Resolve", "Role-play: Similar Experience"][q_num - 11], session.selected_survey[2], False
    if q_num in [14, 15]:
        return ["Comparison", "Current Issue"][q_num - 14], session.selected_unexpected[1], True
    return "General", "General", False


def fallback_questions(session: OpicSession) -> list[str]:
    return [
        "Tell me about yourself.",
        f"You indicated in the survey that you enjoy {session.selected_survey[0]}. Tell me about it in detail. Where do you usually do this activity, what is the place like, and what do you normally do there? Please give me a full description with specific details.",
        f"Let's talk more about {session.selected_survey[0]}. How often do you do it, and when do you usually do it? Walk me through your usual routine from beginning to end, and explain why you like doing it that way.",
        f"Tell me about one memorable experience you had related to {session.selected_survey[0]}. When did it happen, who were you with, and what exactly happened? Also tell me how you felt at the time and why you still remember it.",
        f"Now let's move on to {session.selected_survey[1]}. Describe your general experience with this topic. What do you like about it, what kind of details stand out to you, and how is it connected to your daily life?",
        f"How do you usually spend time on {session.selected_survey[1]}? Tell me about your routine, including where you are, what you do first, and what you do next. Explain what makes this routine enjoyable or useful for you.",
        f"Think of a special or unusual moment related to {session.selected_survey[1]}. Tell me the story in detail from the beginning to the end. What made the situation different from usual, and what did you learn from it?",
        f"Let's talk about {session.selected_unexpected[0]}. Describe your usual experience with this topic in your country or in your daily life. What do people usually do, and how do you personally deal with it?",
        f"Tell me about a past experience related to {session.selected_unexpected[0]}. Try to describe one specific day or situation. What happened, what did you do, and how did the experience affect your opinion about this topic?",
        f"Describe a problem or unexpected situation involving {session.selected_unexpected[0]}. What was the problem, why was it difficult, and how did you handle it? Please include what happened after that.",
        f"I'd like to do a role play about {session.selected_survey[2]}. Imagine I have experience with this topic and you want to know more. Ask me three or four detailed questions about my experience, preferences, and recommendations.",
        f"Now imagine there is a problem related to {session.selected_survey[2]}. You need to explain the situation to someone, ask for help, and suggest a realistic solution. Tell me what you would say in that situation.",
        f"Tell me about a similar real-life experience you had related to {session.selected_survey[2]}. What was the situation, what problem did you face, and how did you solve it? Compare it briefly with the role-play situation.",
        f"Compare your experience with {session.selected_unexpected[1]} in the past and now. What has changed over time, and what has stayed the same? Give me specific examples and explain why those changes happened.",
        f"What is a current issue related to {session.selected_unexpected[1]}? Describe the issue, explain your opinion about it, and tell me how it affects you or people around you. Give reasons and examples to support your answer.",
    ]


PRACTICE_PARTS = ["WHAT", "FEELING", "WHY", "BODY1", "BODY2", "CONCLUSION"]
SENTENCE_BUILDER_LEVELS = ["IM2", "IM3", "IH", "AL"]
SENTENCE_BUILDER_LEVEL_UP_SCORE = 4
SENTENCE_BUILDER_PART_TYPES = [
    ("WHAT", "habit"),
    ("WHAT", "preference"),
    ("FEELING", "emotion"),
    ("FEELING", "comfort"),
    ("WHY", "reason"),
    ("WHY", "benefit"),
    ("BODY", "routine"),
    ("BODY", "past_experience"),
    ("BODY", "detail"),
    ("CONCLUSION", "summary"),
]


def sentence_builder_level_label(level: int) -> str:
    return SENTENCE_BUILDER_LEVELS[min(len(SENTENCE_BUILDER_LEVELS), max(1, level)) - 1]


def sentence_builder_pairs(session: OpicSession) -> list[tuple[str, str]]:
    topic = session.selected_survey[0]
    level = sentence_builder_level_label(session.practice_level)
    bank = {
        "IM2": [
            ("나는 보통 주말에 영화를 봐.", "I usually watch movies on weekends."),
            ("나는 집에서 쉬는 걸 좋아해.", "I like relaxing at home."),
            (f"나는 {topic}에 관심이 있어.", f"I am interested in {topic}."),
            ("나는 가끔 친구들과 카페에 가.", "I sometimes go to a cafe with my friends."),
            ("나는 이 활동이 정말 편하다고 느껴.", "I feel this activity is really relaxing."),
        ],
        "IM3": [
            ("나는 스트레스를 받을 때 산책을 해.", "I go for a walk when I feel stressed."),
            ("그 경험은 아직도 나에게 정말 기억에 남아.", "That experience is still really memorable to me."),
            (f"{topic}은 내 일상생활에 작은 즐거움을 줘.", f"{topic} gives me small joy in my daily life."),
            ("나는 시간이 있을 때마다 그곳에 가려고 해.", "I try to go there whenever I have time."),
            ("그때 나는 긴장했지만 결국 즐거운 시간을 보냈어.", "I was nervous at that time, but I eventually had a great time."),
        ],
        "IH": [
            ("내가 그것을 좋아하는 가장 큰 이유는 기분 전환이 되기 때문이야.", "The main reason I like it is that it helps me refresh my mind."),
            ("처음에는 긴장했지만 시간이 지나면서 훨씬 편해졌어.", "At first I was nervous, but I felt much more comfortable over time."),
            (f"{topic}에 대해 말할 때, 나는 보통 내 실제 경험을 먼저 떠올려.", f"When I talk about {topic}, I usually think of my real experience first."),
            ("그 일이 있은 후로 나는 비슷한 상황에서도 더 침착해졌어.", "After that happened, I became calmer even in similar situations."),
            ("그 순간은 사소해 보였지만 나에게 꽤 큰 의미가 있었어.", "That moment seemed small, but it meant quite a lot to me."),
        ],
        "AL": [
            ("그 경험을 통해 나는 예상치 못한 상황에서도 침착하게 대처하는 법을 배웠어.", "Through that experience, I learned how to stay calm even in unexpected situations."),
            ("과거와 비교해 보면, 요즘 사람들은 이 주제를 훨씬 더 다양한 방식으로 생각하는 것 같아.", "Compared to the past, I think people these days look at this topic in much more diverse ways."),
            (f"{topic}은 단순한 취미라기보다 내가 생각을 정리하고 에너지를 회복하는 방식에 가까워.", f"{topic} is not just a simple hobby; it is more like a way for me to organize my thoughts and regain energy."),
            ("만약 같은 상황이 다시 생긴다면, 나는 더 현실적인 선택을 할 수 있을 것 같아.", "If the same situation happened again, I think I could make a more practical choice."),
            ("이 주제는 내 생활 방식뿐만 아니라 사람들과 소통하는 방식에도 영향을 주었어.", "This topic has influenced not only my lifestyle but also the way I communicate with people."),
        ],
    }
    return bank[level]


def sentence_builder_items(session: OpicSession) -> list[tuple[str, str, str]]:
    level = sentence_builder_level_label(session.practice_level)
    fallback_items = []
    for index, (korean, answer) in enumerate(sentence_builder_pairs(session)):
        part, item_type = SENTENCE_BUILDER_PART_TYPES[index % len(SENTENCE_BUILDER_PART_TYPES)]
        topic = session.selected_survey[index % len(session.selected_survey)] if session.selected_survey else "general"
        fallback_items.append(
            (sentence_builder_key(topic, level, part, item_type), korean, answer)
        )
    return fallback_items


def sentence_builder_key(*parts: str) -> str:
    safe = [str(part) for part in parts]
    return ":".join(re.sub(r"[^a-zA-Z0-9_-]+", "_", item.strip()).strip("_") for item in safe)


def normalize_sentence_builder_answer(answer: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (answer or "").lower()).strip()


def select_sentence_builder_pairs(session: OpicSession, completed_answers: set[str] | None = None) -> list[tuple[str, str]]:
    return [(korean, answer) for _, korean, answer in select_sentence_builder_items(session, completed_answers)]


def select_sentence_builder_items(session: OpicSession, completed_answers: set[str] | None = None) -> list[tuple[str, str, str]]:
    items = sentence_builder_items(session)
    completed = completed_answers or set()
    remaining = [
        item
        for item in items
        if item[0] not in completed and normalize_sentence_builder_answer(item[2]) not in completed
    ]
    return remaining or items


def set_sentence_builder_items(session: OpicSession, items: list[tuple]) -> None:
    session.sentence_builder_keys = [str(item[0]) for item in items]
    session.questions = [str(item[1]) for item in items]
    session.sentence_builder_answers = [str(item[2]) for item in items]
    session.sentence_builder_topics = [str(item[3]) if len(item) > 3 else "" for item in items]
    session.sentence_builder_parts = [str(item[4]) if len(item) > 4 else "" for item in items]
    session.sentence_builder_types = [str(item[5]) if len(item) > 5 else "" for item in items]


def set_sentence_builder_pairs(session: OpicSession, pairs: list[tuple[str, str]]) -> None:
    session.sentence_builder_keys = [
        f"{sentence_builder_level_label(session.practice_level)}:{index}"
        for index, _ in enumerate(pairs)
    ]
    session.questions = [korean for korean, _ in pairs]
    session.sentence_builder_answers = [answer for _, answer in pairs]
    session.sentence_builder_topics = [session.selected_survey[0] if session.selected_survey else "" for _ in pairs]
    session.sentence_builder_parts = [SENTENCE_BUILDER_PART_TYPES[index % len(SENTENCE_BUILDER_PART_TYPES)][0] for index, _ in enumerate(pairs)]
    session.sentence_builder_types = [SENTENCE_BUILDER_PART_TYPES[index % len(SENTENCE_BUILDER_PART_TYPES)][1] for index, _ in enumerate(pairs)]


def sentence_builder_questions(session: OpicSession) -> list[str]:
    return [korean for korean, _ in sentence_builder_pairs(session)]


def sentence_builder_answer(session: OpicSession) -> str:
    if session.sentence_builder_answers:
        index = min(len(session.sentence_builder_answers) - 1, max(0, session.q_num - 1))
        return session.sentence_builder_answers[index]
    pairs = sentence_builder_pairs(session)
    index = min(len(pairs) - 1, max(0, session.q_num - 1))
    return pairs[index][1]


def practice_questions(session: OpicSession) -> list[str]:
    topic = session.selected_survey[0]
    return [
        f"Let's talk naturally about {topic}. To start, what kind of {topic} do you usually like or do most often?",
        f"How do you usually feel when you are talking about {topic} or doing something related to it?",
        f"Why do you think {topic} matters to you, or why do you keep choosing it?",
        f"Can you tell me about one specific experience related to {topic}? When was it, where were you, and what happened first?",
        f"What detail do you remember most from that experience? Tell me what happened next and why that moment stayed with you.",
        f"So overall, how would you wrap up your thoughts about {topic} in one or two final sentences?",
    ]


def guided_topic_label(topic: str) -> str:
    return str(topic or "this topic").strip() or "this topic"


def guided_activity_phrase(topic: str) -> str:
    topic = guided_topic_label(topic)
    lower = topic.lower()
    if lower == "games":
        return "playing games"
    if lower == "tv":
        return "watching TV"
    if lower == "reading":
        return "reading books"
    if lower == "movies":
        return "watching movies"
    if lower == "walking":
        return "going for a walk"
    if lower == "jogging":
        return "jogging"
    if "travel" in lower:
        return "traveling"
    if lower == "parks":
        return "going to parks"
    if lower == "sports":
        return "watching sports"
    if lower == "staying at home":
        return "relaxing at home"
    return topic


def guided_topic_be(topic: str) -> str:
    lower = guided_topic_label(topic).lower()
    if lower in {"games", "sports", "movies", "parks", "holidays"}:
        return "are"
    return "is"


def guided_questions(session: OpicSession) -> list[str]:
    topic = guided_topic_label(session.selected_survey[0] if session.selected_survey else "this topic")
    activity = guided_activity_phrase(topic)
    be = guided_topic_be(topic)
    return [
        (
            f"What do you usually do when you talk about {topic}?: "
            f"I usually enjoy {activity} in my free time. / "
            f"I often spend time {activity} after a busy day. / "
            f"I like {activity} because it fits my daily routine."
        ),
        (
            f"How does {topic} make you feel?: "
            f"{activity.capitalize()} helps me feel relaxed after a long day. / "
            f"I feel refreshed when I spend time {activity}. / "
            f"It makes me feel comfortable and less stressed."
        ),
        (
            f"Why do you like {topic}?: "
            f"I like it because it helps me relax. / "
            f"I enjoy it because I can do it with friends. / "
            f"It is meaningful to me because it gives me a small break."
        ),
        (
            f"Tell me one specific time related to {topic}.: "
            f"Last weekend, I spent time {activity} and felt much better. / "
            f"One time, I enjoyed {activity} with my friends. / "
            f"I remember a day when {activity} helped me clear my mind."
        ),
        (
            "Add one more detail about that experience.: "
            "The best part was that I could forget my stress for a while. / "
            "After that, I felt more comfortable and refreshed. / "
            "I also remember talking and laughing a lot with people around me."
        ),
        (
            f"How would you wrap up your answer about {topic}?: "
            f"Overall, {topic} {be} a simple but important part of my free time. / "
            f"That's why {topic} {be} meaningful to me. / "
            f"So for me, {topic} {be} a good way to relax and recharge."
        ),
    ]


def natural_questions(session: OpicSession) -> list[str]:
    topic = session.selected_survey[0]
    if session.practice_level >= 3:
        return [
            f"Let's have a deeper conversation about {topic}. How is it connected to your daily life these days?",
            f"When you think about {topic}, what feeling or opinion comes up first?",
            f"What is the biggest reason {topic} has been meaningful or useful for you?",
            f"Tell me one specific story about {topic}, including when it happened and who was there.",
            f"What changed after that experience, or what did you learn from it?",
            f"Now summarize your thoughts about {topic} like you are finishing a real conversation.",
        ]
    if session.practice_level == 2:
        return [
            f"Let's talk about {topic}. How often does it come up in your life?",
            f"What do you enjoy or dislike about {topic}?",
            f"Why do you think you feel that way?",
            f"Can you give me a real example related to {topic}?",
            f"What detail from that moment do you still remember?",
            f"So, what would you say is your overall opinion about {topic}?",
        ]
    return [
        f"Hey, let's just chat about {topic}. Do you usually enjoy it?",
        f"What do you like about {topic} the most?",
        f"Why do you think you got interested in it?",
        f"Tell me about one time you did something related to {topic}.",
        f"What happened after that? I'm curious about the details.",
        f"If you had to explain your relationship with {topic} to a friend, what would you say?",
    ]


def script_reading_questions(session: OpicSession) -> list[str]:
    return ["Read the script aloud. Focus on clear word endings and natural rhythm."]


def reset_practice_topic(session: OpicSession) -> None:
    current_topic = session.selected_survey[0] if session.selected_survey else None
    candidates = [topic for topic in SURVEY_ITEMS if topic != current_topic]
    next_topic = random.choice(candidates)
    remaining = [topic for topic in session.selected_survey if topic != next_topic]
    session.selected_survey = [next_topic] + remaining
    session.practice_parts = PRACTICE_PARTS[:]
    if session.mode == "natural_conversation":
        session.questions = natural_questions(session)
        session.blank_starters = [create_blank_starter(q) for q in session.questions]
    elif session.mode == "guided_practice":
        session.questions = guided_questions(session)
    else:
        session.questions = practice_questions(session)
    session.q_num = 1


def create_session(
    questions: list[str] | None = None,
    mode: str = "mock_test",
    practice_level: int = 1,
    completed_sentence_builder_answers: set[str] | None = None,
) -> OpicSession:
    if mode not in {"mock_test", "guided_practice", "practice_conversation", "natural_conversation", "sentence_builder", "sentence_builder_voice", "script_reading", "opic_sentence_builder"}:
        mode = "mock_test"
    max_level = 4 if mode in ("sentence_builder", "sentence_builder_voice", "opic_sentence_builder") else 3
    session = OpicSession(
        id=str(uuid.uuid4()),
        selected_survey=random.sample(SURVEY_ITEMS, 3),
        selected_unexpected=random.sample(UNEXPECTED_TOPICS, 2),
        questions=[],
        mode=mode,
        practice_level=min(max_level, max(1, practice_level)),
    )
    if mode in ("sentence_builder", "sentence_builder_voice"):
        set_sentence_builder_items(
            session,
            select_sentence_builder_items(session, completed_sentence_builder_answers),
        )
    elif mode == "script_reading":
        session.practice_parts = ["READING"]
        session.questions = script_reading_questions(session)
    elif mode in {"guided_practice", "practice_conversation", "natural_conversation"}:
        session.practice_parts = PRACTICE_PARTS[:]
        if mode == "natural_conversation":
            session.questions = natural_questions(session)
            session.blank_starters = [create_blank_starter(q) for q in session.questions]
        elif mode == "guided_practice":
            session.questions = guided_questions(session)
        else:
            session.questions = practice_questions(session)
    elif mode == "opic_sentence_builder":
        session.questions = fallback_questions(session)[1:]
    else:
        session.questions = questions[:15] if questions and len(questions) >= 15 else fallback_questions(session)
    return session

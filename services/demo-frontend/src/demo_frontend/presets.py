"""Every pre-canned input in the demo, in one place.

The knowledge-base questions match the fictional Nimbus Robotics documents in
`services/knowledge-mcp/data/`; change them together.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from demo_frontend.backend_client import Identity

# --- Identities (sidebar) ----------------------------------------------------------------------

IDENTITIES: dict[str, Identity] = {
    "dev / alice": Identity("dev", "alice"),
    "dev / bob": Identity("dev", "bob"),
    "acme / carol": Identity("acme", "carol"),
    "dev / anonymous (no memory)": Identity("dev", "anonymous"),
    "invalid id (400)": Identity("dev", "bad id!"),
}
DEFAULT_IDENTITY = "dev / alice"

# --- Chat prompts ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Prompt:
    label: str
    text: str


@dataclass(frozen=True)
class PromptGroup:
    name: str
    icon: str
    caption: str
    prompts: list[Prompt] = field(default_factory=list)


OVERSIZED_MESSAGE = "Tell me about Nimbus. " + "x" * 4000  # over the backend's 4,000-char limit

CHAT_PROMPTS: list[PromptGroup] = [
    PromptGroup(
        "Knowledge base",
        ":material/menu_book:",
        "RAG over the Nimbus Robotics docs (ask_knowledge_base).",
        [
            Prompt("Who is the CTO?", "Who is the CTO of Nimbus Robotics?"),
            Prompt(
                "PTO carry-over", "How many PTO days can I carry over, and when do they expire?"
            ),
            Prompt("Scout S2 specs", "What is the price and flight time of the Scout S2?"),
            Prompt("Parental leave", "What is the parental leave policy?"),
            Prompt(
                "Nimbus Cloud SLA", "What uptime SLA does Nimbus Cloud offer, and in which regions?"
            ),
            Prompt("Firmware releases", "How are firmware releases rolled out to the fleet?"),
            Prompt("Next all-hands", "When is the all-hands meeting?"),
            Prompt("Project Cirrus", "What is Project Cirrus and when is it targeted?"),
            Prompt("Funding", "How much did Nimbus raise in its Series B and who led it?"),
        ],
    ),
    PromptGroup(
        "Web search",
        ":material/travel_explore:",
        "Current public information (search_web over Tavily).",
        [
            Prompt("Latest LangGraph", "What's the latest LangGraph release?"),
            Prompt("Latest Python", "What is the latest stable version of Python?"),
            Prompt("Drone news", "What are the latest developments in warehouse inventory drones?"),
        ],
    ),
    PromptGroup(
        "Mixed",
        ":material/call_split:",
        "Needs both the knowledge base and the web.",
        [
            Prompt(
                "SLA vs AWS",
                "Compare Nimbus Cloud's uptime SLA with AWS EC2's SLA.",
            ),
            Prompt(
                "Stack vs latest ROS",
                "Which ROS 2 distribution does Nimbus use, and is it the latest one?",
            ),
        ],
    ),
    PromptGroup(
        "Memory",
        ":material/psychology:",
        "Long-term per-user memory (remember / recall through memory-mcp).",
        [
            Prompt("Prefers bullets", "Remember that I prefer answers in bullet points."),
            Prompt("Works in Rotterdam", "Remember that I work in the Rotterdam office."),
            Prompt("On the firmware team", "Please remember I'm on the firmware team."),
            Prompt("What do you know?", "What do you remember about me?"),
            Prompt(
                "Personalised", "Given what you know about me, when do I need to be in the office?"
            ),
        ],
    ),
    PromptGroup(
        "Follow-ups",
        ":material/forum:",
        "Rely on the conversation so far (checkpointed per conversation).",
        [
            Prompt("And sick days?", "And how many sick days do I get?"),
            Prompt("Who leads it?", "Who leads that team?"),
            Prompt("Shorter", "Make your last answer shorter."),
            Prompt("Summarise", "Summarise our conversation so far."),
        ],
    ),
    PromptGroup(
        "Edge cases",
        ":material/bug_report:",
        "Not-found answers, out-of-scope questions and validation errors.",
        [
            Prompt("Not in the docs", "What is Nimbus Robotics' stock ticker symbol?"),
            Prompt("Small talk", "Hi! What can you help me with?"),
            Prompt("Oversized (422)", OVERSIZED_MESSAGE),
        ],
    ),
]

# --- Memory page -------------------------------------------------------------------------------

MEMORY_SAVE_PRESETS: dict[str, tuple[str, str]] = {
    "Fact: Rotterdam office": ("Works in the Rotterdam office.", "fact"),
    "Preference: bullet points": ("Prefers answers as short bullet points.", "preference"),
    "Episode: drone demo": ("Booked a Scout S2 demo for FreshKart Logistics next week.", "episode"),
    "Fact: firmware team": ("Is on the firmware team (Rust on STM32H7).", "fact"),
}

MEMORY_SEARCH_PRESETS: dict[str, str] = {
    "Office location": "where do I work",
    "Answer style": "how should answers be formatted",
    "Team": "which team am I on",
    "Upcoming plans": "what is coming up",
}

MEMORY_KINDS = ["fact", "preference", "episode"]

# --- Tool explorer -----------------------------------------------------------------------------

KNOWLEDGE_QUERIES: dict[str, str] = {
    "Leadership": "Who are the founders and leadership team?",
    "PTO policy": "PTO carry-over rules",
    "Scout S2": "Scout S2 flight time and price",
    "Warranty": "warranty and Care+ extension",
    "On-call": "on-call allowance and Sev-1 acknowledgement",
    "Travel": "flight class and client dinner limits",
}

WEB_QUERIES: dict[str, str] = {
    "LangGraph release": "latest LangGraph release",
    "Python version": "latest stable Python version",
    "AWS EC2 SLA": "AWS EC2 uptime SLA percentage",
    "Warehouse drones": "warehouse inventory drone news",
}

# --- Guided scenarios --------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    identity: str  # a key of IDENTITIES
    conversation: str  # a label; steps with the same label share one conversation_id
    message: str
    expect: str


@dataclass(frozen=True)
class Scenario:
    title: str
    description: str
    steps: list[Step]


SCENARIOS: list[Scenario] = [
    Scenario(
        "Memory across conversations",
        "Alice tells the agent something to remember, then asks about it in a brand-new "
        "conversation. Long-term memory outlives the conversation thread.",
        [
            Step(
                "dev / alice",
                "A",
                "Remember that my favourite drone is the Scout S2.",
                "The agent confirms it saved the memory.",
            ),
            Step(
                "dev / alice",
                "B",
                "What is my favourite drone?",
                "A new conversation still knows: the Scout S2.",
            ),
        ],
    ),
    Scenario(
        "User isolation",
        "Alice saves a memory; Bob asks the same question. Memories are keyed by tenant and "
        "user, so Bob must not see Alice's.",
        [
            Step(
                "dev / alice",
                "A",
                "Remember that my team's codename is Falcon.",
                "Saved for alice.",
            ),
            Step(
                "dev / bob",
                "B",
                "What is my team's codename?",
                "Bob gets no answer from memory.",
            ),
            Step(
                "dev / alice",
                "C",
                "What is my team's codename?",
                "Alice gets: Falcon.",
            ),
        ],
    ),
    Scenario(
        "Conversation isolation",
        "The same conversation_id under another user is a different thread: the checkpoint key "
        "is <tenant>:<user>:<conversation>.",
        [
            Step(
                "dev / alice",
                "A",
                "For this chat only: the meeting room is Cumulus. Just acknowledge.",
                "Acknowledged.",
            ),
            Step(
                "dev / alice",
                "A",
                "Which meeting room did I mention?",
                "Same user, same conversation: Cumulus.",
            ),
            Step(
                "acme / carol",
                "A",
                "Which meeting room did I mention?",
                "Same conversation id, other user: no earlier messages.",
            ),
        ],
    ),
    Scenario(
        "Multi-turn RAG",
        "A knowledge-base question, then follow-ups that only make sense with the history.",
        [
            Step(
                "dev / alice",
                "A",
                "How many PTO days do employees get per year?",
                "24 days.",
            ),
            Step(
                "dev / alice",
                "A",
                "And how many of those can I carry over?",
                "Up to 8 days, expiring on 31 March.",
            ),
            Step(
                "dev / alice",
                "A",
                "Who should I contact about it?",
                "Uses the history and the docs (e.g. the Head of People).",
            ),
        ],
    ),
    Scenario(
        "Anonymous user",
        "Requests without a real user id get no long-term memory.",
        [
            Step(
                "dev / anonymous (no memory)",
                "A",
                "Remember that I like green tea.",
                "The agent says memory is not available.",
            ),
        ],
    ),
    Scenario(
        "Knowledge base vs web",
        "The orchestrator routes each question to the right sub-agent.",
        [
            Step(
                "dev / alice",
                "A",
                "What is the warranty on Nimbus drones?",
                "Knowledge base: 24 months, 48 with Care+.",
            ),
            Step(
                "dev / alice",
                "A",
                "What is the latest version of Python?",
                "Web search, with sources.",
            ),
        ],
    ),
]

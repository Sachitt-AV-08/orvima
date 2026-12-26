package `in`.orvima.daemon

/** Keeps a job honest: what kind of help is wanted, and whether "done" can be true yet. */
object Doing {
    private val guide = Regex(
        "\\b(show me (how|where|what to)|show (it|this|that|them) to me|guide me|walk me through|teach me|take me through|" +
            "help me (learn|understand|find out) how|how (do|can|should|would) (i|we|you)|how to)\\b|\\bshow me[.!?]*$",
        RegexOption.IGNORE_CASE,
    )

    /** The person wants to be shown on their own screen, and to press things themself. */
    fun wantsGuide(text: String) = guide.containsMatchIn(text.trim())

    /** How often an AI that says it is finished without having done anything is sent back. */
    const val SENT_BACK = 2

    /**
     * Why it can't be finished yet, for the AI, or null when it can. [did] counts steps that worked, [marked] the
     * things pointed at. [answer] says the person only asked something, so words are enough.
     */
    fun tooEarly(showMe: Boolean, did: Int, marked: Int, answer: Boolean, failed: Boolean): String? = when {
        failed -> null
        showMe && marked == 0 ->
            "not finished: you have shown the person nothing. Open the app they need with open_app, then mark the first thing to press."
        !showMe && did == 0 && !answer ->
            "not finished: you have done nothing yet, so it can't be done. Take the first step now."
        else -> null
    }

    /** The last few lines of the chat, so that "show it to me" has something to point back to. */
    fun before(chat: List<Pair<String, String>>): String = chat.takeLast(6).filter { it.second.isNotBlank() }
        .joinToString("\n") { (who, said) -> (if (who == "user") "Person: " else "You: ") + said.replace('\n', ' ').take(300) }
}

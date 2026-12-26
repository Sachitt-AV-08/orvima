package `in`.orvima.daemon

/** Keeps a job honest: what kind of help is wanted, and whether "done" can be true yet. */
object Doing {
    private val guide = Regex(
        "\\b(show me (how|where|what to)|show (it|this|that|them) to me|guide me|walk me through|teach me|take me through|" +
            "help me (learn|understand|find out) how|how (do|can|should|would) (i|we|you)|how to)\\b|\\bshow me[.!?]*$",
        RegexOption.IGNORE_CASE,
    )

    /** Something that is on a phone. "How do I cook rice" is a question, not a tour of the screen. */
    private val onAPhone = Regex(
        "\\b(phone|mobile|android|apps?|settings?|screens?(?:hots?)?|wi-?fi|bluetooth|hotspot|battery|notifications?|wallpaper|ringtone|volume|brightness|" +
            "(?:dark|night|silent|airplane|flight|incognito) mode|do not disturb|photos?|gallery|camera|contacts?|messages?|chats?|calls?|e-?mails?|inbox|accounts?|passwords?|" +
            "profile|stor(?:y|ies) on|status|reels?|posts?|channel|playlists?|subscri\\w+|download\\w*|install\\w*|uninstall\\w*|log ?(?:in|out)|sign (?:in|out|up)|" +
            "qr|upi|otp|alarms?|timers?|reminders?|keyboard|language|backup|storage|cache|permissions?|mobile data|sim|location|vpn|developer options|" +
            "font size|text (?:size|bigger|larger)|turn (?:on|off)|turn .{1,30} (?:on|off)|switch (?:on|off)|enable|disable|unlock|(?:un)?mute|(?:un)?block|(?:un)?pin|" +
            "whatsapp|insta(?:gram)?|youtube|gmail|google|chrome|facebook|messenger|telegram|snapchat|spotify|amazon|flipkart|paytm|phonepe|gpay|netflix|linkedin|" +
            "twitter|swiggy|zomato|uber|ola|maps|calendar|play store|files?|here)\\b",
        RegexOption.IGNORE_CASE,
    )
    private val that = Regex("\\b(it|this|that|them|these|those)\\b|\\b(?:show me|guide me|show me (?:how|where)|walk me through)[.!?]*$", RegexOption.IGNORE_CASE)

    /** The person wants to be shown on their own screen, and to press things themself. */
    fun wantsGuide(text: String): Boolean {
        val asked = guide.find(text.trim()) ?: return false
        val about = text.trim().substring(asked.range.first)
        // "How does it work" names nothing, but "show it to me" points back to what was talked about.
        return onAPhone.containsMatchIn(text) || that.containsMatchIn(about) && about.length < 40
    }

    private val polite = Regex(
        "^(?:(?:hey|hi|hello|ok|okay|so|now|just|quickly|please|kindly|orvima|(?:can|could|will|would) you|i (?:want|need) you to|i(?: would|'d) like (?:you )?to|i want to|let's)\\b[, ]*)+",
        RegexOption.IGNORE_CASE,
    )

    /** What is asked, without "hey Orvima, can you please". */
    fun bare(text: String): String = text.trim().replace('\u2019', '\'').let { said -> said.replace(polite, "").trim().ifEmpty { said } }

    private val job = Regex(
        "^(?:open|launch|start|play|pause|search|look up|find me|google|" +
            "turn (?:on|off|up|down)|switch (?:on|off)|set|send|message|text|call|share|post|upload|book|order|navigate|directions|take me to|" +
            "scroll|tap|press|type|go (?:to|back)|close|mute|unmute|(?:un)?install|read (?:my|the|out)|check my|clear my|change my|take a|" +
            "(?:increase|decrease|raise|lower) the|make (?:a|the) (?:call|payment|screen|phone)|reply|respond|remind me|forward|delete|remove|(?:un)?block|enable|disable|" +
            "add .*\\b(?:contact|event|reminder|alarm|calendar|cart|(?:\\w+ )?list|note|playlist)|create an? (?:event|reminder|alarm|contact|note|group|folder)|" +
            "pay|recharge|transfer|record|follow|unfollow|like|subscribe|comment|save (?:this|it|the)|copy|paste|screenshot)\\b",
        RegexOption.IGNORE_CASE,
    )
    private val question = Regex(
        "^(?:hi|hey|hello|thanks?|thank you|good (?:morning|evening|night)|what|who|whom|whose|why|when|where|which|how|is|are|was|were|do|does|did|should|tell me|give me|suggest|recommend)\\b",
        RegexOption.IGNORE_CASE,
    )
    private val onThisPhone = Regex("\\b(my|me on|this|that|here|screen|phone|notifications?|open|app|unread|missed)\\b", RegexOption.IGNORE_CASE)

    /** Surely nothing to do on the phone, so there is no need to look at the screen for it. */
    fun onlyTalk(text: String): Boolean {
        val said = bare(text)
        if (text.replace(polite, "").isBlank()) return true // a greeting
        return !isJob(text) && (wordsOnly.containsMatchIn(said) || question.containsMatchIn(said) && !onThisPhone.containsMatchIn(said))
    }

    private val today = Regex(
        "\\b((?:the|latest|live|cricket|football|match|current) scores?|scorecard|who(?: is|'s)? winning|who won|weather|forecast|(?:latest|today's|top|the) news|" +
            "(?:upcoming|next|today's|tomorrow's|tonight's|live|cricket|football|ipl|t20|odi|test|world cup|india(?:n|'s)?) (?:\\w+ )?(?:match(?:es)?|fixtures?|games? (?:today|tonight|tomorrow))|" +
            "match(?:es)? (?:today|tonight|tomorrow|schedule|for|of|between)|(?:match|train|flight|movie|ipl|cricket|football) (?:schedule|timings?|status|fixtures?)|(?:showtimes|points table)|" +
            "when (?:is|does) .{2,40} (?:play|match|release|releasing|come out)\\w*|(?:petrol|diesel|gold|silver|bitcoin) (?:price|rate)|" +
            "price of|exchange rate|share price|traffic (?:on|in|to|now))\\b",
        RegexOption.IGNORE_CASE,
    )

    /** Something to do on the phone, not something to talk about. */
    fun isJob(text: String) = wantsGuide(text) || job.containsMatchIn(bare(text))

    /** A question only today's web can answer. Orvima opens it there, because an AI would have to guess. */
    fun needsToday(text: String) = today.containsMatchIn(text) && !wordsOnly.containsMatchIn(bare(text)) && !wantsGuide(text)

    /** Something to be written or explained, whatever it is about. */
    private val wordsOnly = Regex(
        "^(?:write|draft|compose|explain|describe|define|translate|summari[sz]e|why|how (?:do|does|did)|what (?:is|are) (?:a|an)\\b|(?:what's|what is) the (?:difference|meaning|definition)|" +
            "tell me (?:a|an|about how) )|\\b(?:poem|essay|haiku|joke|short story|difference between|meaning of)\\b",
        RegexOption.IGNORE_CASE,
    )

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

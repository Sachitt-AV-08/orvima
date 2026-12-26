package `in`.orvima.daemon

/** Where a request goes. One place decides it, for what is typed and what is said. */
enum class Route {
    MAKER, LAPTOP, GUIDE, LINK, APP, JOB, ANSWER;

    companion object {
        /** A link that does the request, or its first part. */
        fun link(text: String): Direct.Job? = Direct.of(text) ?: if (Doing.needsToday(text)) Direct.web(text) else null

        /** [touch] says Orvima may press things on this phone now, [cutOff] that the phone took that away before. */
        fun of(text: String, touch: Boolean, cutOff: Boolean = false): Route {
            val link = link(text)
            return when {
                About.answer(text) != null -> MAKER
                Laptop.jobFor(text) != null -> LAPTOP
                Doing.wantsGuide(text) && (!touch || cutOff) -> GUIDE
                link != null && (link.whole || !touch) -> LINK
                !touch && Brain.appToOpen(text) != null -> APP
                if (touch) Doing.onlyTalk(text) else !Doing.isJob(text) -> ANSWER
                else -> JOB
            }
        }
    }
}

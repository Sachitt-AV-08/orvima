package `in`.orvima.daemon

/** Where a request goes. One place decides it, for what is typed and what is said. */
enum class Route {
    MAKER, LAPTOP, MUSIC, GUIDE, LINK, APP, JOB, ANSWER;

    companion object {
        /** A link that does the request, or its first part. */
        fun link(text: String): Direct.Job? = Direct.of(text) ?: if (Doing.needsToday(text)) Direct.web(text) else null

        /** [touch] says Orvima may press things on this phone now, [cutOff] that the phone took that away before. */
        fun of(text: String, touch: Boolean, cutOff: Boolean = false): Route {
            val link = link(text)
            return when {
                About.answer(text) != null -> MAKER
                Laptop.jobFor(text) != null -> LAPTOP
                Tune.of(text) != null -> MUSIC
                // A phone that takes the permission away does so the moment another app opens. So what a link can do, a link does.
                Doing.wantsGuide(text) -> GUIDE // it uses the permission when that is there, and does without when not
                link != null && (link.whole || !touch || cutOff) -> LINK
                (!touch || cutOff) && Brain.appToOpen(text) != null -> APP
                if (touch) Doing.onlyTalk(text) else !Doing.isJob(text) -> ANSWER
                else -> JOB
            }
        }
    }
}

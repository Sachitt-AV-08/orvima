package `in`.orvima.daemon

/** Who made Orvima. As in about.py: the same name from every AI, and without one. */
object About {
    const val MAKER = "A V Sachitt"
    const val FACT = "Orvima was made by $MAKER. If someone asks who made, built, created or owns you, say so. " +
        "The AI model that writes your words is whichever one the person chose, and may be another company's."

    private val asked = Regex(
        "(?:(?:hey|hi|hello|ok|okay|so|and|please|orvima|nila) )*(?:(?:can|could|will) you )?(?:(?:tell me|do you know|say) )?" +
            "(?:who(?:'s| is| are| was)? (?:has |have |had |actually |really )*(?:made|built|created|developed|designed|invented|founded|makes|coded|programmed)" +
            " (?:you|orvima|nila|this|this app|the app)" +
            "|who(?:'s| is| are) (?:your|the) (?:maker|creator|developer|founder|owner|inventor)s?(?: of (?:orvima|nila|this app))?" +
            "|who owns (?:you|orvima)|who(?:'s| is) behind (?:you|orvima))(?: (?:up|exactly|then|please|orvima|nila))*",
        RegexOption.IGNORE_CASE,
    )

    /** The answer when the whole question is who made Orvima, or null. */
    fun answer(text: String): String? {
        val plain = text.replace('\u2019', '\'').replace(Regex("[?!.,]+"), " ").replace(Regex("\\s+"), " ").trim()
        return if (plain.length < 90 && asked.matches(plain)) "$MAKER made me." else null
    }
}

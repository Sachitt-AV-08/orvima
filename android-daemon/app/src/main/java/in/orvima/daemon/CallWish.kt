package `in`.orvima.daemon

/** When to ring: at the end, only if it fails or gets stuck, only if something turned out true, or not at all. */
enum class CallWhen { END, PROBLEM, IF, NEVER }

/**
 * Whether the person's own words ask to be rung about a task: "do this and call me when it's done", "only ring me if
 * it fails". The computer reads the same sentences with the same rules (call_wish.py), and both are held to
 * tests/call_wishes.tsv.
 */
data class CallWish(val at: CallWhen, val condition: String = "") {
    companion object {
        private val I = RegexOption.IGNORE_CASE
        private const val WHEN = "when|whenever|once|after|as soon as|the moment|until|before"
        private const val SOFT = "(?:only|just|please|also|then|right away|immediately|but)"
        private const val BY_CALL = "(?:by|with|over|on|through|via)\\s+(?:an?\\s+|the\\s+|my\\s+)?(?:phone\\s*call|phone|call)\\b"
        private const val SAY = "(?:inform|tell|notify|update|alert)\\s+me|let\\s+me\\s+know"

        private val quoted = Regex("\"[^\"]*\"|“[^”]*”|‘[^’]*’|(?<!\\w)'[^']*'(?!\\w)")
        private val call = Regex(
            "\\b(?:(?:call|ring|phone|buzz)\\s+me\\b(?:\\s+(?:back|up)\\b)?" +
                "|give\\s+me\\s+an?\\s+(?:quick\\s+)?(?:phone\\s*)?(?:call|ring|buzz)\\b(?:\\s+back\\b)?" +
                "|(?:$SAY)\\s+(?:only\\s+)?$BY_CALL)(?:\\s+on\\s+(?:my|the)\\s+(?:phone|mobile|cell)\\b)?",
            I,
        )
        private val lateCall = Regex(
            "\\b(?:$SAY)\\s+(.{3,100}?),?\\s+(?:by|with|over|through|via)\\s+(?:an?\\s+)?(?:phone\\s*)?call\\b", I,
        )
        private val tail = Regex(
            "^(?:$|[,)(–—-]|(?:$SOFT\\s+)*(?:$WHEN|if|in case|unless|then|only|later|afterwards|at the end|and|or|with|please" +
                "|about|so|either way|to (?:tell|say|let|report|confirm))\\b)",
            I,
        )
        private val asked = Regex("^(?:$SOFT\\s+|,\\s*)*($WHEN|if|in case|unless)\\s+([^,]+)", I)
        private val askedFirst = Regex("(?:^|\\W)($WHEN|if|in case)\\s+([^,]{2,160}?)(?:,\\s*|\\s+)(?:$SOFT\\s+)*$", I)
        private val toOrvima = Regex("(?:^|[,)–—-]|\\b(?:and|$SOFT|so|or|plus|you|that|it|done|finished|ready))\\s*$", I)
        private val notACondition =
            Regex("\\b(?:to|can|could|will|would|should|must|might|may|please have (?:him|her|them))\\s*$", I)
        private val saying = Regex(
            "\\b(?:text|message|msg|tell|ask|reply|write|say|saying|says|type|post|comment|whatsapp|dm|email|mail|remind)\\b", I,
        )
        private val not =
            Regex("\\b(?:don'?t|do\\s+not|never|no\\s+need\\s+to|need\\s+not|needn'?t|not\\s+to)\\s+(?:\\w+\\s+)?$", I)
        private val notAtAll = Regex("\\bwithout\\s+(?:calling|ringing|phoning)\\s+me\\b", I)
        private val toAPerson = Regex(
            "^\\W*(?:when|whenever|once|if|as soon as)\\s+(?:you'?re|you\\s+are|you'?ve|you\\s+have|you\\s+get|you\\s+can|you\\s+reach)\\s+" +
                "(?:\\w+\\s+)?(?:free|available|back|home|up|around|awake|able|time|a\\s+(?:minute|moment|second|chance)|there|here)\\b" +
                "|^\\W*(?:when|whenever|if|as soon as)\\s+you\\s+can\\b",
            I,
        )
        private val problem = Regex(
            "\\b(?:fail\\w*|go(?:es)?\\s+wrong|went\\s+wrong|errors?|problems?|trouble|stuck|issues?|(?:doesn|didn|can|couldn|won)'?t" +
                "|cannot|not\\s+(?:work|finish|able)\\w*" +
                "|need\\w*\\s+(?:me|my|help|anything|permission|approval|an?\\s+(?:ok\\w*|answer|decision))|have\\s+a\\s+question)\\b",
            I,
        )
        private val finish = Regex("\\b(?:done|finish\\w*|complet\\w*|over|ready|through|ends?|ended)\\b", I)

        private fun wish(found: MatchResult): CallWish {
            val word = found.groupValues[1].lowercase()
            val condition = found.groupValues[2].trim(' ', ',').replace(Regex("\\s+(?:please|then|only)$", I), "")
            if (word == "before" || problem.containsMatchIn(condition)) return CallWish(CallWhen.PROBLEM)
            if (word in setOf("if", "in case", "unless") && !finish.containsMatchIn(condition)) return CallWish(CallWhen.IF, condition)
            return CallWish(CallWhen.END)
        }

        private fun inSentence(sentence: String): CallWish? {
            var never = notAtAll.containsMatchIn(sentence)
            for (found in call.findAll(sentence)) {
                val before = sentence.substring(0, found.range.first)
                val after = sentence.substring(found.range.last + 1).trim()
                // The last clause: "Email Ravi the file and call me" says nothing to Ravi about calling.
                val clause = before.split(Regex(",|\\b(?:and|then|also)\\b")).last()
                if (!tail.containsMatchIn(after) || toAPerson.containsMatchIn(after) || saying.containsMatchIn(clause)) continue
                val later = asked.find(after)
                val word = later?.groupValues?.get(1)?.lowercase()
                if (not.containsMatchIn(before)) {
                    if (later != null && (word == "unless" || word == "until")) return wish(later)
                    never = true
                    continue
                }
                var first = askedFirst.find(before)
                if (first != null && (
                        notACondition.containsMatchIn(before) ||
                            saying.containsMatchIn(before.substring(0, first.range.first).split(",").last())
                        )
                ) first = null
                if (first == null && !toOrvima.containsMatchIn(before)) continue
                if (later != null && word != "unless") return wish(later)
                return first?.let(::wish) ?: CallWish(CallWhen.END)
            }
            lateCall.find(sentence)?.let { late ->
                return asked.find(late.groupValues[1])?.let(::wish) ?: CallWish(CallWhen.END)
            }
            return if (never) CallWish(CallWhen.NEVER) else null
        }

        /** What was asked about being rung, or null if nothing was said of it. */
        fun of(text: String): CallWish? {
            val plain = quoted.replace(text.replace('’', '\''), " … ")
            var never: CallWish? = null
            for (part in plain.split(Regex("(?<=[.!?])\\s+|[\\n;]+"))) {
                val head = part.substringBefore(':')
                val sentence = if (head != part && saying.containsMatchIn(head)) head else part
                val found = inSentence(sentence.trim().trimEnd('.', '!', '?').trim()) ?: continue
                if (found.at != CallWhen.NEVER) return found
                never = never ?: found
            }
            return never
        }

        /** The YES or NO that [told] asked for, and the summary without it. */
        fun verdict(summary: String): Pair<Boolean?, String> {
            val said = Regex("^\\s*(yes|no)\\b\\s*[:.,–—-]*\\s*", I).find(summary) ?: return null to summary
            val rest = summary.substring(said.range.last + 1).replaceFirstChar { it.uppercase() }
            return (said.groupValues[1].lowercase() == "yes") to rest
        }
    }

    /** What the AI is told besides the goal, so that it does not try to do the ringing. */
    fun told(): String = if (at == CallWhen.NEVER) "" else {
        "Orvima itself rings the person about this when it ends, if they asked for that. Do not place or arrange that call. " +
            "Words meant for somebody else stay as they are.\n" +
            if (at != CallWhen.IF) "" else
                "When you finish, begin the summary with YES: if this turned out to be true, or NO: if it did not, and then " +
                    "give the facts. This: $condition\n"
    }

    /** What to say when it rings, or null when it should stay quiet. */
    fun report(goal: String, ok: Boolean, summary: String): TaskReport? {
        val (yes, facts) = verdict(summary)
        val quiet = at == CallWhen.NEVER || (ok && (at == CallWhen.PROBLEM || (at == CallWhen.IF && yes == false)))
        if (quiet) return null
        val told = (if (at == CallWhen.IF) facts else summary).trim().ifEmpty { if (ok) "It is finished." else "It did not say why." }
        // The result first. They know what they asked, and nobody wants to hear their own words read back.
        val text = if (ok) told else "“${goal.trim().trimEnd('.', '!', '?').take(80)}” did not finish. $told Nothing more will happen until you ask again."
        return TaskReport("here-${System.currentTimeMillis()}", if (ok) "Task finished" else "Task did not finish", safeToSay(text).take(900))
    }
}

private val codeWord = Regex("\\b(?:codes?|otp|pin|passcode|cvv|cvc|verification|one[- ]time|2fa)\\b", RegexOption.IGNORE_CASE)
private val code = Regex("(?<![\\w.,:$€£₹])\\d(?:[ -]?\\d){2,9}(?![\\w%])")
private val cardNumber = Regex("(?<![\\w.])(?:\\d[ -]?){12,18}\\d(?!\\w)")
private val password =
    Regex("\\b(pass(?:word|code|phrase)|pin|cvv|secret|api[ _-]?key|token)\\b\\s*(?:is|was|[=:])\\s*\\S+", RegexOption.IGNORE_CASE)

/** Without passwords, codes and card numbers: a report is spoken, and may wait in the notifications. */
fun safeToSay(text: String): String {
    val hidden = cardNumber.replace(password.replace(text) { "${it.groupValues[1]} hidden" }, "hidden")
    return hidden.split(Regex("(?<=[.!?])\\s+")).joinToString(" ") { if (codeWord.containsMatchIn(it)) code.replace(it, "hidden") else it }
}

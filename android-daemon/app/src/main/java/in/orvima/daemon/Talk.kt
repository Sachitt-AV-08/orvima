package `in`.orvima.daemon

import okhttp3.OkHttpClient
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** One question to the AI that settles both things at once: whether something is to be done, and if not, the answer. */
object Talk {
    /** How Orvima speaks. Without this an AI tells who made it in every answer. */
    const val MANNERS = "Answer what was asked and nothing more, in one or two short sentences. Never introduce yourself, never say who made you, and never give the date or time, " +
        "unless that is what was asked. Asked about yourself, say what you can do. Your voice is a man's, so speak of yourself in the masculine: in Hindi करता हूँ, सकता हूँ, never करती or सकती."

    /** What it came to: [job] is a short English command, [answer] is said as it is. Both are null when nothing usable came. */
    data class Turn(val job: String?, val answer: String?)

    fun rules(aloud: Boolean, now: Date = Date()) = "You are Orvima, a calm and capable assistant on the person's phone. The person speaks an Indian language, maybe written with English letters. " +
        "Look at their LAST message and write exactly one of these two:\n" +
        "DO: one short plain English command, when something is to be done on the phone or looked up. Such as: open Instagram / search for cat videos on YouTube / play Telugu songs / " +
        "show me how to change my wallpaper / speak Telugu. Keep people's names, song titles and the words of a message exactly as they are.\n" +
        "SAY: your answer, when words are enough. Write it in the language of the last message, " +
        (if (aloud) "ALWAYS in that language's own letters (Hindi in Devanagari, Telugu in Telugu letters, Kannada in Kannada letters), even when the message came in " +
            "English letters, because a voice reads it aloud. No brackets" else "in the letters it was written in") + ".\n" +
        "You can look things up: for a score, price, date, schedule, weather or news that you don't know for certain, write DO: search for it on Google, in English words. Never say that " +
        "you don't know it or can't look it up. If the last message only makes sense with what was said before, use that. If they ask you to talk in another language, write DO: speak " +
        "and its English name. Never say that you did or will do something on the phone. $MANNERS ${About.FACT} " +
        "Only if you need it: now it is ${SimpleDateFormat("EEEE d MMMM yyyy, HH:mm", Locale.US).format(now)}."

    fun read(reply: String): Turn {
        val said = reply.trim().trim('"', '`', '*').trim()
        val job = Regex("^DO\\s*:\\s*(.+)", RegexOption.IGNORE_CASE).find(said)?.groupValues?.get(1)?.trim()?.trim('"')
        if (!job.isNullOrBlank()) return Turn(job.take(300), null)
        val answer = said.replace(Regex("^(?:SAY|Orvima)\\s*:\\s*", RegexOption.IGNORE_CASE), "").trim()
        return Turn(null, answer.ifEmpty { null })
    }

    /** [before] is what was said until now, oldest first, as who and what. Not on the main thread. */
    fun ask(http: OkHttpClient, key: String, address: String, model: String, before: List<Pair<String, String>>, said: String, aloud: Boolean): Turn {
        val talk = before.takeLast(6).joinToString("") { (who, words) -> "$who: ${words.take(400)}\n" }
        return read(Brain.soonest(http, key, address, model, rules(aloud), "${talk}Person: $said"))
    }
}

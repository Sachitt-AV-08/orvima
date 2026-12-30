package `in`.orvima.daemon

import java.net.URLEncoder

/** Jobs an ordinary link can do: search somewhere, or show the way. They need no permission and no AI. */
object Direct {
    /** [whole] is false when the person asked for more than this, so it is only the first part. */
    data class Job(val url: String, val words: String, val whole: Boolean, val app: String = "")

    /** Browsers people name. The page opens in that one if it is on the phone, and in their usual one if not. */
    private const val BROWSERS = "brave|chrome|google chrome|firefox|edge|microsoft edge|opera|opera mini|vivaldi|duckduckgo|samsung internet|tor browser"

    private val places = listOf(
        Triple("youtube", "YouTube", "https://www.youtube.com/results?search_query="),
        Triple("google maps|maps", "Maps", "https://www.google.com/maps/search/?api=1&query="),
        Triple("play store|google play", "the Play Store", "https://play.google.com/store/search?q="),
        Triple("spotify", "Spotify", "https://open.spotify.com/search/"),
        Triple("wikipedia", "Wikipedia", "https://en.wikipedia.org/w/index.php?search="),
        Triple("amazon", "Amazon", "https://www.amazon.in/s?k="),
        Triple("google|the web|the internet|the net|the browser|my browser", "Google", "https://www.google.com/search?q="),
    )
    private const val LOOK = "(?:search(?: up| for)?|look(?: up| for)|find(?: me)?|play|type)"
    private val more = Regex(
        "(?:,\\s*|\\s+)(?:(?:and|then)\\s+)+(?=(?:play|open|tap|press|click|select|choose|send|share|like|subscribe|order|buy|book|call|tell|read|show|start|download|add|save|pick|watch|message)\\b)",
        RegexOption.IGNORE_CASE,
    )

    fun of(asked: String): Job? {
        val text = Doing.bare(asked).trimEnd('.', '!', '?', ' ').replace(Regex(",? (?:please|for me|now)$", RegexOption.IGNORE_CASE), "")
        way(text)?.let { return it }
        for ((names, label, url) in places) {
            val inside = Regex("^(?:open|go to|launch)\\s+(?:the\\s+)?(?:$names)(?:\\s+app)?\\s*(?:,|and|then|to)?\\s*(?:then\\s+)?$LOOK\\s+(.+)$", RegexOption.IGNORE_CASE)
            val at = Regex("^$LOOK\\s+(.+?)\\s+(?:on|in|using)\\s+(?:$names)((?:\\s+(?:and|then)\\s+.+)?)$", RegexOption.IGNORE_CASE)
            val named = Regex("^(?:search\\s+)(?:$names)\\s+for\\s+(.+)$", RegexOption.IGNORE_CASE)
            val hit = at.find(text) ?: inside.find(text) ?: named.find(text) ?: continue
            return made(hit.groupValues[1], label, url, hit.groupValues.getOrElse(2) { "" }.isNotBlank())
        }
        Regex("^(?:open|go to|launch|use)\\s+(?:the\\s+)?($BROWSERS)(?:\\s+(?:app|browser))?\\s*(?:,|and|then|to)?\\s*(?:then\\s+)?$LOOK\\s+(.+)$", RegexOption.IGNORE_CASE).find(text)
            ?.let { hit -> return made(hit.groupValues[2], hit.groupValues[1].titled(), places.last().third, false)?.copy(app = hit.groupValues[1]) }
        Regex("^$LOOK\\s+(.+?)\\s+(?:on|in|using|with)\\s+(?:the\\s+)?($BROWSERS)(?:\\s+(?:app|browser))?$", RegexOption.IGNORE_CASE).find(text)
            ?.let { hit -> return made(hit.groupValues[1], hit.groupValues[2].titled(), places.last().third, false)?.copy(app = hit.groupValues[2]) }
        // Only the first part of it: which one to play is left to the person, or to a job.
        Regex("^play\\s+(?!store\\b)(.{2,})$", RegexOption.IGNORE_CASE).find(text)?.let { return made(it.groupValues[1], "YouTube", places.first().third, true) }
        val anywhere = Regex("^(?:google|search for|search up|look up|search)\\s+(.+)$", RegexOption.IGNORE_CASE).find(text) ?: return null
        return made(anywhere.groupValues[1], "Google", places.last().third, false)
    }

    /** A search on the web, for a question that needs today's answer. */
    fun web(question: String) = made(question, "Google", places.last().third, false)!!.copy(whole = true)

    private fun way(text: String): Job? {
        val to = Regex("^(?:navigate to|directions to|take me to|show me the way to|how do i get to)\\s+(.+)$", RegexOption.IGNORE_CASE).find(text) ?: return null
        val (place, whole) = first(to.groupValues[1])
        return Job("https://www.google.com/maps/dir/?api=1&destination=${enc(place)}", "Opened the way to $place.", whole)
    }

    private fun made(what: String, label: String, url: String, furtherWork: Boolean): Job? {
        val (query, whole) = first(what.replace(Regex("^(?:for|up)\\s+", RegexOption.IGNORE_CASE), ""))
        if (query.isBlank()) return null
        return Job(url + enc(query), "Searched $label for “$query”.", whole && !furtherWork)
    }

    /** What to look for, and whether that was all. */
    private fun first(text: String): Pair<String, Boolean> {
        val cut = more.find(text) ?: return text.trim() to true
        return text.substring(0, cut.range.first).trim() to false
    }

    private fun String.titled() = lowercase().split(' ').joinToString(" ") { it.replaceFirstChar(Char::uppercase) }

    private fun enc(text: String) = URLEncoder.encode(text, "UTF-8").replace("+", "%20")
}

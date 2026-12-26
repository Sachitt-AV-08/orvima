package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Test

/** What people really say, said in many ways. Each has to go to the right place, with and without the screen permission. */
class ManyRequestsTest {
    private val before = listOf(
        "", "please ", "Hey Orvima, ", "orvima ", "can you ", "Could you please ", "hey orvima can you ", "ok orvima, ", "I want you to ", "i'd like you to ", "just ", "Hi orvima, please ",
    )

    /** Off, then on: where it goes without the permission to press things, and with it. */
    private fun all(off: Route, on: Route, said: List<String>, ways: List<String> = before): List<String> = said.flatMap { what ->
        ways.flatMap { way ->
            listOf(false to off, true to on).mapNotNull { (touch, want) ->
                val text = way + if (way.isEmpty()) what else what.replaceFirstChar { it.lowercase() }
                Route.of(text, touch).takeIf { it != want }?.let { "“$text” touch=$touch went to $it, not $want" }
            }
        }
    }

    private fun none(wrong: List<String>) = assertEquals("${wrong.size} wrong:\n" + wrong.take(60).joinToString("\n"), 0, wrong.size)

    @Test fun `opening an app`() = none(
        all(Route.APP, Route.JOB, listOf("Open WhatsApp", "open instagram", "Launch Spotify", "start the camera", "open my calculator", "open up chrome", "open the clock app", "Open YouTube!", "open settings please", "open Gmail now")),
    )

    @Test fun `searching and finding the way`() = none(
        all(Route.LINK, Route.LINK, listOf(
            "Search YouTube for lofi beats", "search for cheap flights to Goa on google", "Open YouTube and search for rick roll", "find running shoes on amazon", "look up black holes on wikipedia",
            "search spotify for arijit singh", "navigate to Bangalore airport", "take me to the nearest hospital", "directions to MG Road", "search for best laptops 2026", "google the tallest building", "play believer on youtube",
        )),
    )

    @Test fun `only the first part can be done by a link`() = none(
        all(Route.LINK, Route.JOB, listOf(
            "Open YouTube and search for rick roll and play the first one", "search amazon for a phone stand and add it to the cart", "find despacito on spotify and play it", "play despacito", "play some calm music",
        )),
    )

    @Test fun `what is new today is looked up`() = none(
        all(Route.LINK, Route.LINK, listOf(
            "what's the cricket score", "Who won the match yesterday", "what is the weather in Chennai", "will the weather be good tomorrow", "latest news", "what's the price of gold", "dollar to rupee exchange rate", "how is the traffic to the airport",
        ), listOf("", "hey orvima, ", "orvima ", "ok orvima, ")),
    )

    @Test fun `jobs in apps`() = none(
        all(Route.JOB, Route.JOB, listOf(
            "Send mom a message on WhatsApp saying I'm late", "text Ravi that I reached", "call dad", "turn on bluetooth", "turn the volume up".replace("turn the volume up", "turn up the volume"), "set an alarm for 7 am",
            "read my notifications", "check my battery and call me when you know", "scroll down", "take a screenshot", "reply to Priya with ok", "remind me to drink water at 5", "delete the last photo", "increase the brightness",
            "post this photo on Instagram", "order a pizza from Swiggy", "book a cab to the station", "pay the electricity bill", "add milk to the shopping list", "create an event for Monday 10 am", "mute my phone", "follow nasa on instagram",
            "change my wallpaper", "close all apps", "like the last reel", "record the screen", "install Duolingo", "clear my cache",
        )),
    )

    @Test fun `being shown how`() = none(
        all(Route.GUIDE, Route.JOB, listOf(
            "show me how to change my wallpaper", "guide me on how to upload reels on instagram", "show me how to turn on dark mode", "teach me to block someone on WhatsApp", "walk me through setting an alarm",
            "show me where the wifi password is", "show me how to clear the cache",
        )) + all(Route.GUIDE, Route.JOB, listOf(
            "how do I turn on developer options", "how can I turn off notifications", "How do I log out of Gmail?", "how to add a story on insta", "how do i make the text bigger", "how to share my location", "show it to me", "Show me!", "show me how",
        ), listOf("", "hey orvima, ", "orvima ", "ok ")),
    )

    @Test fun `questions and words are answered, and nothing is touched`() = none(
        all(Route.ANSWER, Route.ANSWER, listOf(
            "what is photosynthesis", "who is the president of France", "why is the sky blue", "how do I cook rice", "how to lose weight", "how do I tie a tie", "how do volcanoes work", "write a poem about the weather", "explain how weather forecasts work",
            "write a mail to my boss asking for leave", "translate good morning to Hindi", "what is the difference between weather and climate", "tell me a joke", "what's the meaning of life", "hello", "thanks", "good morning",
            "summarize the French revolution", "how do I change a tyre", "teach me about black holes".replace("teach me about", "tell me about"), "give me three ideas for dinner", "how should I prepare for an interview", "define entropy",
            "how to train for a marathon", "how do I get better at chess", "when did India become independent", "is a tomato a fruit", "recommend a good book", "why did the news about Pluto upset people",
        ), listOf("", "please ", "hey orvima, ", "orvima ", "can you ", "ok orvima, ")),
    )

    @Test fun `jobs for the laptop`() = none(
        all(Route.LAPTOP, Route.LAPTOP, listOf(
            "on my laptop, open Notepad", "on my computer open the report", "open Notepad on my laptop", "play the video on my pc", "find my invoice on the computer", "in my laptop search for the budget file", "send the file from my laptop",
        )),
    )

    @Test fun `who made it`() = none(all(Route.MAKER, Route.MAKER, listOf("who made you", "Who created you?", "who is your developer", "who built orvima"), listOf("", "hey orvima, ", "orvima ", "ok ")))

    @Test fun `nothing makes it fall over`() {
        val odd = listOf("", " ", "?", "!!!", "open", "on my laptop", "show", "a".repeat(20_000), "open " + "x ".repeat(5_000), "😀😀😀", "मौसम कैसा है", "open व्हाट्सएप", "please please please", "orvima", "hey orvima", "\n\n", "%s %d \\ \" '", "search for", "play", "((((((", "on my laptop on my laptop on my laptop")
        for (text in odd) for (touch in listOf(true, false)) {
            val begun = System.nanoTime()
            Route.of(text, touch)
            val took = (System.nanoTime() - begun) / 1_000_000
            assertEquals("“${text.take(20)}” took $took ms", true, took < 1_500)
        }
    }

    @Test fun `a named browser is opened by a link, with or without the permission`() {
        for (said in listOf("open brave and search for cat videos", "Open Brave, search cat videos", "search cat videos in brave", "hey orvima, open brave browser and look up cat videos")) for (touch in listOf(true, false)) {
            assertEquals(said, Route.LINK, Route.of(said, touch, true))
            val job = Route.link(said)!!
            assertEquals(said, "brave", job.app.lowercase())
            assertEquals(said, "https://www.google.com/search?q=cat%20videos", job.url)
        }
    }

    @Test fun `matches and timetables are looked up, not guessed`() {
        for (said in listOf("what are the upcoming matches for India", "upcoming matches of india", "when is the next india match", "ipl schedule", "gold rate", "train timings to mysore")) assertEquals(said, Route.LINK, Route.of(said, false))
        for (said in listOf("write a poem about a cricket match", "what is a test match", "how does a football match work")) assertEquals(said, Route.ANSWER, Route.of(said, false))
    }

    @Test fun `once the phone has taken the permission away, opening an app does not need it`() {
        assertEquals(Route.APP, Route.of("open instagram", true, true))
    }
}

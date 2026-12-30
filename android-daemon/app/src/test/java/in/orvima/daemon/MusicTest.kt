package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MusicTest {
    @Test fun `music is asked for in many ways`() {
        val asked = mapOf(
            "play some music" to Tune.Any, "Play music." to Tune.Any, "play telugu songs" to Tune.Radio("Telugu"), "hey orvima, play some hindi music please" to Tune.Radio("Hindi"),
            "play telugu radio" to Tune.Radio("Telugu"), "play lofi" to Tune.Find("lofi"), "play some calm music" to Tune.Find("calm"), "pause the music" to Tune.Pause, "stop the music" to Tune.Pause,
            "resume the song" to Tune.Resume, "next song" to Tune.Next, "skip this song" to Tune.Next, "previous song" to Tune.Back, "open music" to Tune.Open,
            "play my songs" to Tune.Mine, "play my liked songs" to Tune.Liked, "play my favourite songs" to Tune.Liked,
        )
        for ((said, tune) in asked) {
            assertEquals(said, tune, Tune.of(said)?.let { if (it is Tune.Find) Tune.Find(it.words.removeSuffix(" music")) else it })
            assertEquals(said, Route.MUSIC, Route.of(said, false))
        }
    }

    @Test fun `a song by its name, or in another app, goes there as before`() {
        for (said in listOf("play Naatu Naatu", "play lofi on youtube", "play some music on spotify", "play telugu songs on YouTube", "pause", "stop", "open youtube", "what is music", "who sang this song")) {
            assertNull(said, Tune.of(said))
            assertNotEquals(said, Route.MUSIC, Route.of(said, false))
        }
        assertEquals(Route.LAPTOP, Route.of("play some music on my laptop", false))
    }

    @Test fun `common requests in Hindi and Telugu are understood without an AI`() {
        val asked = mapOf(
            "यूट्यूब खोलो" to "open YouTube", "व्हाट्सएप खोल दो।" to "open WhatsApp", "తెలుగు పాటలు పెట్టు" to "play Telugu songs", "యూట్యూబ్ ఓపెన్ చెయ్యి" to "open YouTube",
            "youtube kholo" to "open youtube", "hindi gaane chalao" to "play Hindi songs", "telugu patalu pettu" to "play Telugu songs", "हिंदी गाने चलाओ" to "play Hindi songs",
            "कुछ गाने बजाओ" to "play some music", "instagram open cheyyi" to "open instagram",
        )
        for ((said, english) in asked) {
            assertTrue(said, Tongue.foreign(said))
            assertEquals(said, english, Tongue.quick(said))
        }
        assertNull(Tongue.quick("रवि को बोलो कि मैं देर से आऊँगा"))
        for (said in listOf("open youtube", "play some music", "tell Karan I am late", "what is a karaoke bar", "search for pasta recipes", "call Pampa")) assertFalse(said, Tongue.foreign(said))
    }

    @Test fun `the language is told by the letters`() {
        assertEquals(Tongue.TELUGU, Tongue.of("నేను YouTube తెరిచాను")); assertEquals(Tongue.HINDI, Tongue.of("ठीक है, हो गया")); assertEquals(Tongue.MARATHI, Tongue.of("ठीक आहे, झाले"))
        assertEquals(Tongue.ENGLISH, Tongue.of("All done")); assertEquals(Tongue.ENGLISH, Tongue.of(""))
        for (t in Tongue.entries) assertEquals(t, Tongue.of(t.sample))
        assertFalse(OwnVoice.knows("సరే")); assertTrue(OwnVoice.knows("ठीक है")); assertTrue(OwnVoice.knows("Fine"))
    }

    @Test fun `short answers come back in the language they were asked in`() {
        assertEquals("YouTube తెరిచాను.", Tongue.answer(Tongue.TELUGU, "Opened YouTube."))
        assertEquals("YouTube खोल दिया।", Tongue.answer(Tongue.HINDI, "Opened YouTube."))
        assertEquals("Opened YouTube.", Tongue.answer(Tongue.ENGLISH, "Opened YouTube."))
        assertEquals("I couldn't find it.", Tongue.answer(Tongue.TELUGU, "I couldn't find it."))
    }

    @Test fun `only songs that may be played are listed`() {
        val answer = """{"data":[{"id":"a1","title":" One ","duration":200,"user":{"name":"Asha"},"artwork":{"480x480":"https://x/1.jpg"}},
            {"id":"b2","title":"Paid","duration":200,"is_stream_gated":true},{"id":"c3","title":"Blip","duration":5},{"id":"d4","title":"Gone","duration":90,"is_delete":true}]}"""
        val song = Music.songs(answer).single()
        assertEquals("One", song.title); assertEquals("Asha", song.by); assertEquals("https://api.audius.co/v1/tracks/a1/stream?app_name=Orvima", song.url)
        assertTrue(Music.songs("{}").isEmpty())
        assertEquals(song, Song.read(song.json()))
    }

    @Test fun `only stations that are up and safe are listed, once each`() {
        fun one(name: String, url: String, up: Int = 1) = """{"stationuuid":"$name","name":"$name","url_resolved":"$url","lastcheckok":$up,"state":"Telangana"}"""
        val got = Music.stations("[${one("A", "https://a")},${one("a", "https://a2")},${one("B", "http://b")},${one("C", "https://c", 0)}]")
        assertEquals(listOf("A"), got.map { it.title })
        assertTrue(got.single().live)
    }
}

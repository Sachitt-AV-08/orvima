package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TongueTest {
    @Test
    fun `a language that is named is the one to go on in`() {
        for ((said, tongue) in mapOf(
            "Telugu" to Tongue.TELUGU, "telugu." to Tongue.TELUGU, "speak in Kannada" to Tongue.KANNADA, "Switch to Hindi please" to Tongue.HINDI,
            "Hindi mein baat karo" to Tongue.HINDI, "telugu lo matladu" to Tongue.TELUGU, "తెలుగులో మాట్లాడు" to Tongue.TELUGU, "हिंदी में बात करो" to Tongue.HINDI,
            "ಕನ್ನಡದಲ್ಲಿ ಮಾತನಾಡಿ" to Tongue.KANNADA, "English" to Tongue.ENGLISH,
        )) assertEquals(said, tongue, Tongue.asked(said))
    }

    @Test
    fun `other requests that name a language are left alone`() {
        for (said in listOf("play Telugu songs", "translate this to Hindi", "open Instagram", "type Telugu", "what is Kannada", "search for hindi movies on YouTube")) {
            assertNull(said, Tongue.asked(said))
        }
    }

    @Test
    fun `what the first recording asked for is understood at once`() {
        assertEquals("open YouTube", Tongue.quick("యూట్యూబ్ ఓపెన్ చేసి చూపగలరా"))
        assertEquals("open Instagram", Tongue.quick("ಇನ್ಸ್ಟಾಗ್ರಾಮ್ ಓಪನ್ ಮಾಡಿ"))
        assertEquals("Instagram ತೆರೆದಿದ್ದೇನೆ.", Tongue.answer(Tongue.KANNADA, "Opened Instagram."))
        assertEquals(Tongue.TELUGU, Tongue.asked("तेलुगू"))
    }

    @Test
    fun `one reply is a job or an answer`() {
        assertEquals(Talk.Turn("search for IPL 2027 start date on Google", null), Talk.read("DO: search for IPL 2027 start date on Google\nSAY: ok"))
        assertEquals(Talk.Turn(null, "मेरा नाम ओर्विमा है।"), Talk.read("SAY: मेरा नाम ओर्विमा है।"))
        assertEquals(Talk.Turn(null, "नमस्ते।"), Talk.read("नमस्ते।"))
        assertEquals(Talk.Turn(null, null), Talk.read("  "))
        assertEquals(Tongue.KANNADA, Tongue.asked(Talk.read("DO: speak Kannada").job!!))
        assertEquals(Route.LINK, Route.of("search for IPL 2027 start date on Google", touch = false))
    }

    @Test
    fun `Indian languages in English letters are not taken for English`() {
        for (said in listOf("aapka naam kya hai", "Kya Naam aur Vima hai", "nee peru enti", "nuvvu ela unnav", "nimma hesarenu", "tum kaise ho")) assertTrue(said, Tongue.foreign(said))
        for (said in listOf("open Instagram", "what is the weather today", "show me how to change my wallpaper", "send hi to mom", "play some music", "tell me about Hyderabad", "call me at nine", "is there a meeting today")) {
            assertFalse(said, Tongue.foreign(said))
        }
    }
}

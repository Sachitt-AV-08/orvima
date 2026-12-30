package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.UnknownHostException

class BrainTest {
    @Test
    fun `a key says which service it is for`() {
        assertEquals("Google Gemini", Brain.home("AIzaMadeUp")?.name)
        assertEquals("Claude", Brain.home(" sk-ant-made-up ")?.name)
        assertEquals("https://openrouter.ai/api/v1", Brain.home("sk-or-v1-made-up")?.base)
        assertEquals("https://integrate.api.nvidia.com/v1", Brain.home("nvapi-made-up")?.base)
        assertEquals("https://api.groq.com/openai/v1", Brain.home("gsk_made_up")?.base)
    }

    @Test
    fun `without a key or an address there is no AI, and it says so`() {
        assertNull(Brain.home(""))
        assertFalse(Brain.ready("", "  "))
        assertTrue(Brain.why(Brain.NotSet()).contains("free one in Settings"))
    }

    @Test
    fun `the old home addresses are never used, also when an older version saved them`() {
        assertNull(Brain.home("", "http://192.168.31.32:8765/v1"))
        assertNull(Brain.home("", "http://192.168.31.133:11434/v1/"))
        assertEquals("https://openrouter.ai/api/v1", Brain.home("sk-or-v1-x", "http://192.168.31.32:8765/v1")?.base)
    }

    @Test
    fun `an address of one's own is used`() {
        assertEquals("http://10.0.0.5:11434/v1", Brain.home("", "http://10.0.0.5:11434/v1/")?.base)
        assertEquals(listOf("mine", "bhaasm:v2.1"), Brain.home("", "http://10.0.0.5:11434/v1", "mine")?.models)
    }

    @Test
    fun `what went wrong is told in plain words, without the service's own text`() {
        val refused = Brain.Refused(403, "Google Gemini", "API key AIzaSecret not valid")
        assertTrue(Brain.why(refused).contains("didn't accept the key"))
        assertFalse(Brain.why(refused).contains("AIza"))
        assertTrue(Brain.why(Brain.Refused(429, "x", "")).contains("free limit"))
        assertTrue(Brain.why(UnknownHostException("host")).contains("internet"))
    }

    @Test
    fun `only a plain request to open one app works without an AI`() {
        assertEquals("YouTube", Brain.appToOpen("Open YouTube"))
        assertEquals("calculator", Brain.appToOpen("please open the calculator app."))
        assertNull(Brain.appToOpen("Open YouTube and search for calm music"))
        assertNull(Brain.appToOpen("open https://example.com"))
        assertNull(Brain.appToOpen("What is on my screen?"))
    }
}

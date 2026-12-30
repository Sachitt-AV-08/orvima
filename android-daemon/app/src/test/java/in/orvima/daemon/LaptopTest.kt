package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LaptopTest {
    @Test fun `the code in the picture is read`() {
        val got = LinkCode.read("orvima://link?c=ABCDEFGHJKMN&h=192.168.1.20,10.0.0.4&p=8331&n=Study%20PC")!!
        assertEquals(LinkCode("ABCDEFGHJKMN", listOf("192.168.1.20", "10.0.0.4"), 8331, "Study PC"), got)
    }

    @Test fun `anything else is no code`() {
        for (text in listOf("", "https://orvima.in", "orvima://link?c=SHORT&h=192.168.1.2&p=8331", "orvima://other?c=ABCDEFGHJKMN")) assertNull(text, LinkCode.read(text))
    }

    @Test fun `a code can't send the phone out to the internet`() {
        assertEquals(listOf("172.16.0.9"), LinkCode.read("orvima://link?c=ABCDEFGHJKMN&h=8.8.8.8,evil.example,172.16.0.9,999.1.1.1&p=8331&n=x")!!.hosts)
        for (host in listOf("192.169.1.1", "172.32.0.1", "11.0.0.1", "127.0.0.1", "10.0.0")) assertFalse(host, LinkCode.near(host))
    }

    @Test fun `a typed code may have dashes and small letters`() {
        assertEquals("ABCDEFGHJKMN", LinkCode.plain("abcd-efgh jkmn"))
        assertNull(LinkCode.plain("ABCD-EFGH-JKM0"))
        assertNotNull(LinkCode.of("ABCD-EFGH-JKMN", "192.168.0.2", "8331", ""))
    }

    /** Made with Python's hmac, which the computer uses. */
    @Test fun `the proof is the same as the computer's`() {
        assertEquals("8e33050af0562bba376bbd04027ea7941ca56d6d9cfc7052801034edc3380fa9", LinkProof.of("ABCDEFGHJKMN", "laptop", "00112233445566778899aabbccddeeff", "ab".repeat(32)))
        assertTrue(LinkProof.same("AB12", "ab12"))
        assertFalse(LinkProof.same("ab12", "ab13"))
    }

    @Test fun `a job for the laptop is noticed, wherever it is said`() {
        assertEquals("open Notepad", Laptop.jobFor("on my laptop, open Notepad"))
        assertEquals("open Notepad and write hello", Laptop.jobFor("open Notepad and write hello on my laptop"))
        assertEquals("find my invoice", Laptop.jobFor("Hey Orvima, on my computer find my invoice"))
        for (other in listOf("open Instagram", "search for a new laptop", "buy a stand for my laptop", "show me how to turn on wifi on my laptop")) assertNull(other, Laptop.jobFor(other))
    }

    @Test fun `the laptop's question is said in plain words`() {
        val note = "this starts Mail, which is not a known app or website"
        assertEquals("Open Mail?", LaptopAsks.what("Needs your OK: Open Mail. $note", note))
        assertEquals("This starts Mail, which is not a known app or website.", LaptopAsks.why(note))
        val risky = "irreversible or financial action detected; classified with plan context. Window: Mail"
        assertEquals("Click Send?", LaptopAsks.what("Needs your OK: Click Send. $risky", risky))
        assertEquals("It may not be possible to undo this, or it may cost money. It is in the window “Mail”.", LaptopAsks.why(risky))
        assertEquals("May it go on?", LaptopAsks.what("", ""))
    }
}

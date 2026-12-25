package `in`.orvima.daemon

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CallWishTest {
    /** The same sentences the computer is tested with, so both understand the same thing. */
    @Test
    fun readsTheSameAsTheComputer() {
        val lines = File("../../tests/call_wishes.tsv").readLines().filter { it.isNotBlank() }
        assertTrue(lines.size > 30)
        val wrong = lines.filter { line ->
            val (at, condition, text) = line.split("\t")
            val got = CallWish.of(text)
            (got?.at?.name?.lowercase() ?: "none") != at || (got?.condition ?: "") != condition
        }
        assertEquals(emptyList<String>(), wrong)
    }

    @Test
    fun ringsOnlyWhenAsked() {
        val end = CallWish(CallWhen.END)
        assertEquals("Task finished", end.report("tidy up", true, "All tidy.")!!.headline)
        assertTrue(end.report("tidy up", false, "No room.")!!.text.contains("It did not finish. No room."))
        val problem = CallWish(CallWhen.PROBLEM)
        assertNull(problem.report("tidy up", true, "All tidy."))
        assertEquals("Task did not finish", problem.report("tidy up", false, "No room.")!!.headline)
        val price = CallWish(CallWhen.IF, "it is under 500")
        assertNull(price.report("shoes", true, "NO: it is 799."))
        assertTrue(price.report("shoes", true, "YES: it is 450.")!!.text.endsWith("It is 450."))
        assertTrue("not knowing is worth a call", price.report("shoes", true, "It is 450.") != null)
        assertNull(CallWish(CallWhen.NEVER).report("tidy up", false, "No room."))
    }

    @Test
    fun codesAreNotSpoken() {
        val said = safeToSay("Your code is 482913. The password is hunter2. You paid 1500 rupees.")
        assertFalse(said.contains("482913") || said.contains("hunter2"))
        assertTrue(said.contains("1500"))
    }
}

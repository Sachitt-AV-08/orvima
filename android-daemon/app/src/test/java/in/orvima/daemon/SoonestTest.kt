package `in`.orvima.daemon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class SoonestTest {
    @Test
    fun `a slow first model is overtaken, a quick one is not`() {
        assertEquals("b", Brain.first(listOf("a", "b"), 50) { if (it == "a") Thread.sleep(1500); it })
        val asked = mutableListOf<String>()
        assertEquals("a", Brain.first(listOf("a", "b"), 1000) { synchronized(asked) { asked += it }; it })
        assertEquals(listOf("a"), asked)
    }

    @Test
    fun `one that fails is replaced, and it fails only when all did`() {
        assertEquals("b", Brain.first(listOf("a", "b"), 1000) { if (it == "a") error("busy") else it })
        assertEquals("a", Brain.first(listOf("a", "b"), 50) { if (it == "b") error("busy") else it.also { Thread.sleep(300) } })
        assertThrows(IllegalStateException::class.java) { Brain.first(listOf("a", "b"), 1000) { error("busy") } }
    }
}

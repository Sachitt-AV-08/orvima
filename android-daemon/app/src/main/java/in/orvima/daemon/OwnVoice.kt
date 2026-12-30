package `in`.orvima.daemon

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import android.content.Context
import android.os.Handler
import android.os.Looper
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import java.nio.LongBuffer
import java.security.MessageDigest
import java.text.Normalizer
import java.util.Random
import kotlin.concurrent.thread
import kotlin.math.abs
import kotlin.math.roundToInt

/** The sound of the laptop's Vision voice: lower, warm, clear, with a little room around it. As in voice.py. */
object VisionSound {
    const val PITCH = .9012504626f

    /** Asked of the voice, so that it is as fast as wanted once lowering the pitch has stretched it. */
    const val SPEED = .95f / PITCH

    private val warm = arrayOf(
        doubleArrayOf(0.000386903700015, 0.00077380740003, 0.000386903700015, -1.96002305883, 0.964070482715),
        doubleArrayOf(1.0, -2.0, 1.0, -1.97917107387, 0.980368570818),
    )
    private val clear = arrayOf(
        doubleArrayOf(0.0168191501071, 0.0336383002141, 0.0168191501071, -1.54296931524, 0.779263195331),
        doubleArrayOf(1.0, -2.0, 1.0, -1.76769661466, 0.857693522056),
    )

    fun of(voice: FloatArray, rate: Int): FloatArray {
        if (voice.isEmpty()) return voice
        var out = lower(voice)
        val low = band(out, warm)
        for (i in out.indices) out[i] += .55f * .725f * low[i]
        val high = band(out, clear)
        for (i in out.indices) out[i] += .22f * high[i]
        val late = rate / 20
        if (late < out.size) {
            val room = FloatArray(out.size)
            for (i in late until out.size) room[i] = out[i - late] * .4f + room[i - late] * .4f
            out = FloatArray(out.size) { out[it] + room[it] * .35f }
        }
        val peak = out.maxOf { abs(it) }
        if (peak > 0) for (i in out.indices) out[i] = out[i] / peak * .9f
        return out
    }

    /** Lower by being played slower, with a smooth curve between the samples. */
    private fun lower(from: FloatArray): FloatArray {
        fun at(i: Int) = from[i.coerceIn(0, from.size - 1)]
        return FloatArray((from.size / PITCH).toInt()) { n ->
            val place = n * PITCH.toDouble()
            val i = place.toInt()
            val t = (place - i).toFloat()
            val a = at(i - 1); val b = at(i); val c = at(i + 1); val d = at(i + 2)
            b + .5f * t * (c - a + t * (2 * a - 5 * b + 4 * c - d + t * (3 * (b - c) + d - a)))
        }
    }

    /** Once forwards and once backwards, so that nothing shifts in time. */
    private fun band(from: FloatArray, parts: Array<DoubleArray>): FloatArray {
        val x = DoubleArray(from.size) { from[it].toDouble() }
        repeat(2) {
            for (p in parts) {
                var one = 0.0
                var two = 0.0
                for (i in x.indices) {
                    val y = p[0] * x[i] + one
                    one = p[1] * x[i] - p[3] * y + two
                    two = p[2] * x[i] - p[4] * y
                    x[i] = y
                }
            }
            x.reverse()
        }
        return FloatArray(x.size) { x[it].toFloat() }
    }

    fun wav(sound: FloatArray, rate: Int): ByteArray {
        val out = ByteBuffer.allocate(44 + sound.size * 2).order(ByteOrder.LITTLE_ENDIAN)
        out.put("RIFF".toByteArray()).putInt(36 + sound.size * 2).put("WAVEfmt ".toByteArray()).putInt(16).putShort(1).putShort(1)
            .putInt(rate).putInt(rate * 2).putShort(2).putShort(16).put("data".toByteArray()).putInt(sound.size * 2)
        for (s in sound) out.putShort((s.coerceIn(-1f, 1f) * 32767).roundToInt().toShort())
        return out.array()
    }
}

/**
 * Orvima's voice, made on this phone. Nothing that is said leaves it. The voice itself is Supertonic 3 by Supertone
 * (OpenRAIL-M licence), fetched once: on Wi-Fi by itself, or when the person asks for it.
 */
object OwnVoice {
    private const val FROM = "https://huggingface.co/csukuangfj2/sherpa-onnx-supertonic-3-tts-int8-2026-05-11/resolve/cca5a0e6c96e1d2c720986bf7e75fcc81dee3ae4/"
    private const val RATE = 44100
    private const val CHUNK = 3072
    private const val STEPS = 8
    private const val WHO = 8
    private const val REST_MS = 180_000L

    private class Part(val name: String, val size: Long, val sha: String)

    private val parts = listOf(
        Part("voice.bin", 517168, "67d5209b0ee8ce6c74105ffbe12fe6a7628aea3b4ba2fcb308a4a67938a93ce8"),
        Part("unicode_indexer.bin", 262144, "8402ca48e5189a8950138580b0fff64db6f072f24ac07cd54ba8b2fbb9883b30"),
        Part("duration_predictor.int8.onnx", 3700147, "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
        Part("vocoder.int8.onnx", 25991073, "e923d60f53f95eb1ce235f1dc33ec56d9c057823c96fa6f8acf98f32b0da6152"),
        Part("text_encoder.int8.onnx", 36416150, "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
        Part("vector_estimator.int8.onnx", 78400833, "20cd86fa5c6effedfda0e7cffe5b0569ca401c440a0c3a1d72bf39286c0db3fd"),
    )
    private val whole = parts.sumOf { it.size }
    private val main by lazy { Handler(Looper.getMainLooper()) }

    /** How much of it is here while it is being fetched, 0 to 100, or -1. */
    @Volatile
    var coming = -1
        private set

    /** Why the last try to fetch it did not work, or "". */
    @Volatile
    var problem = ""
        private set

    private fun home(context: Context) = File(context.applicationContext.filesDir, "voice")

    /** The person turned it on. It is heavier and starts later than the phone's voices, so it never takes over by itself. */
    fun wanted(context: Context) = prefs(context).getBoolean("own_voice", false)

    fun want(context: Context, on: Boolean) = prefs(context).edit().putBoolean("own_voice", on).apply()

    private fun prefs(context: Context) = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)

    fun ready(context: Context) = parts.all { File(home(context), it.name).length() == it.size }

    /** By itself, but only on Wi-Fi that costs nothing, and once a day at most when it did not work. */
    fun fetchQuietly(context: Context, client: OkHttpClient) {
        val prefs = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE)
        val network = context.getSystemService(android.net.ConnectivityManager::class.java)
        val now = System.currentTimeMillis()
        if (!wanted(context) || ready(context) || network.isActiveNetworkMetered || !prefs.getBoolean("tts_enabled", true)) return
        if (now - prefs.getLong("voice_tried", 0) < 86_400_000L && now > prefs.getLong("voice_tried", 0)) return
        prefs.edit().putLong("voice_tried", now).apply()
        fetch(context, client)
    }

    fun fetch(context: Context, client: OkHttpClient) {
        if (coming >= 0 || ready(context)) return
        coming = 0
        problem = ""
        val home = home(context)
        thread {
            try {
                home.mkdirs()
                if (home.usableSpace < whole * 2) throw IOException("no room")
                var done = 0L
                for (part in parts) {
                    val file = File(home, part.name)
                    if (file.length() != part.size) bring(client, part, file) { coming = ((done + it) * 100 / whole).toInt() }
                    done += part.size
                }
            } catch (e: Exception) {
                problem = if (e.message == "no room") "There isn't enough room on this phone. It needs about 300 MB for a moment." else "It didn't arrive. Check your internet and tap again."
            } finally {
                coming = -1
            }
        }
    }

    /** One file, kept only if it is exactly the one expected. */
    private fun bring(client: OkHttpClient, part: Part, to: File, sofar: (Long) -> Unit) {
        val half = File(to.path + ".part")
        val sum = MessageDigest.getInstance("SHA-256")
        client.newCall(Request.Builder().url(FROM + part.name).build()).execute().use { answer ->
            if (!answer.isSuccessful) throw IOException("HTTP ${answer.code}")
            val from = answer.body?.byteStream() ?: throw IOException("nothing came")
            FileOutputStream(half).use { out ->
                val some = ByteArray(1 shl 16)
                var got = 0L
                while (true) {
                    val n = from.read(some)
                    if (n < 0) break
                    got += n
                    if (got > part.size) throw IOException("too long")
                    out.write(some, 0, n)
                    sum.update(some, 0, n)
                    sofar(got)
                }
            }
        }
        if (sum.digest().joinToString("") { "%02x".format(it) } != part.sha) {
            half.delete()
            throw IOException("not the expected file")
        }
        if (!half.renameTo(to)) throw IOException("could not keep it")
    }

    private class Mind(private val home: File) {
        val env: OrtEnvironment = OrtEnvironment.getEnvironment()
        private fun open(name: String): OrtSession = OrtSession.SessionOptions().use {
            it.setIntraOpNumThreads(4)
            env.createSession(File(home, "$name.int8.onnx").path, it)
        }

        val length = open("duration_predictor")
        val reader = open("text_encoder")
        val shaper = open("vector_estimator")
        val throat = open("vocoder")
        val letters: IntArray = File(home, "unicode_indexer.bin").readBytes().let { b ->
            IntArray(b.size / 4).also { ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN).asIntBuffer().get(it) }
        }
        val manner = FloatArray(50 * 256)
        val pace = FloatArray(8 * 16)

        init {
            val all = ByteBuffer.wrap(File(home, "voice.bin").readBytes()).order(ByteOrder.LITTLE_ENDIAN)
            all.position(48)
            val numbers = all.slice().order(ByteOrder.LITTLE_ENDIAN).asFloatBuffer()
            numbers.position(WHO * manner.size)
            numbers.get(manner)
            numbers.position(10 * manner.size + WHO * pace.size)
            numbers.get(pace)
        }

        fun close() = listOf(length, reader, shaper, throat).forEach { it.close() }
    }

    private var mind: Mind? = null
    private val rest = Runnable { thread { sleep() } }

    /** It takes much memory, so it is put away when nothing has been said for a while. */
    @Synchronized
    fun sleep() {
        mind?.close()
        mind = null
    }

    /** The words as one sound, or null if it can't. Not on the main thread. */
    @Synchronized
    fun say(context: Context, text: String, speed: Float): ByteArray? = try {
        main.removeCallbacks(rest)
        val m = mind ?: Mind(home(context)).also { mind = it }
        VisionSound.wav(VisionSound.of(speak(m, text, speed * VisionSound.SPEED), RATE), RATE)
    } catch (_: Exception) {
        null
    } catch (_: OutOfMemoryError) {
        sleep()
        null
    } finally {
        main.postDelayed(rest, REST_MS)
    }

    /** It was taught English and Hindi, and would only stumble over other Indian letters. */
    fun knows(text: String) = Tongue.of(text).let { it == Tongue.ENGLISH || it == Tongue.HINDI }

    /** What the voice can read: plain letters, its own marks for the language, and an end to the sentence. */
    fun letters(text: String, known: IntArray): LongArray {
        val hindi = text.any { it in '\u0900'..'\u097F' }
        val clean = Normalizer.normalize(
            text.replace(Regex("[–—‑]"), "-").replace(Regex("[“”]"), "\"").replace(Regex("[‘’]"), "'")
                .replace("₹", if (hindi) "रुपये " else "rupees ").replace("&", " and ").replace("%", " percent").replace("@", " at ")
                .replace(Regex("[\\[\\]|/_→←\\p{So}\\p{Cs}\\p{Cn}]"), " ").replace(Regex("\\s+"), " ").trim(),
            Normalizer.Form.NFKD,
        ).let { if (it.isNotEmpty() && it.last() !in ".!?;:,'\")।") "$it." else it }
        val language = if (hindi) "hi" else "en"
        return "<$language>$clean</$language>".mapNotNull { known.getOrNull(it.code)?.takeIf { id -> id >= 0 }?.toLong() }.toLongArray()
    }

    private fun speak(m: Mind, text: String, speed: Float): FloatArray {
        val ids = letters(text, m.letters)
        val open = mutableListOf<AutoCloseable>()
        fun numbers(of: FloatArray, vararg shape: Long) = OnnxTensor.createTensor(m.env, FloatBuffer.wrap(of), shape).also { open += it }
        try {
            val n = ids.size.toLong()
            val words = OnnxTensor.createTensor(m.env, LongBuffer.wrap(ids), longArrayOf(1, n)).also { open += it }
            val allWords = numbers(FloatArray(ids.size) { 1f }, 1, 1, n)
            val manner = numbers(m.manner, 1, 50, 256)
            val seconds = m.length.run(mapOf("text_ids" to words, "style_dp" to numbers(m.pace, 1, 8, 16), "text_mask" to allWords)).use {
                (it[0] as OnnxTensor).floatBuffer.get(0) / speed
            }
            val samples = (seconds * RATE).toInt().coerceIn(CHUNK, RATE * 40)
            val long = (samples + CHUNK - 1) / CHUNK
            val read = m.reader.run(mapOf("text_ids" to words, "style_ttl" to manner, "text_mask" to allWords)).also { open += it }
            val chance = Random()
            val shape = longArrayOf(1, 144, long.toLong())
            var sound = FloatArray(144 * long) { chance.nextGaussian().toFloat() }
            val allSound = numbers(FloatArray(long) { 1f }, 1, 1, long.toLong())
            val steps = numbers(floatArrayOf(STEPS.toFloat()), 1)
            for (k in 0 until STEPS) {
                OnnxTensor.createTensor(m.env, FloatBuffer.wrap(sound), shape).use { now ->
                    m.shaper.run(
                        mapOf(
                            "noisy_latent" to now, "text_emb" to read[0] as OnnxTensor, "style_ttl" to manner, "latent_mask" to allSound,
                            "text_mask" to allWords, "current_step" to numbers(floatArrayOf(k.toFloat()), 1), "total_step" to steps,
                        ),
                    ).use { sound = all(it[0] as OnnxTensor) }
                }
            }
            val spoken = OnnxTensor.createTensor(m.env, FloatBuffer.wrap(sound), shape).use { last ->
                m.throat.run(mapOf("latent" to last)).use { all(it[0] as OnnxTensor) }
            }
            return spoken.copyOf(minOf(samples, spoken.size))
        } finally {
            open.asReversed().forEach { it.close() }
        }
    }

    private fun all(tensor: OnnxTensor) = tensor.floatBuffer.let { FloatArray(it.remaining()).also { out -> it.get(out) } }
}

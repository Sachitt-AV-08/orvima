package `in`.orvima.daemon

import android.content.Context
import android.content.Intent
import android.os.Build
import android.speech.RecognizerIntent

/** The languages Orvima speaks and understands. [sample] is what it says when that one is chosen. */
enum class Tongue(val code: String, val own: String, private val letters: CharRange?, val sample: String) {
    ENGLISH("en", "English", null, "All right, English it is."),
    HINDI("hi", "हिन्दी", '\u0900'..'\u097F', "ठीक है, अब से हम हिन्दी में बात करेंगे।"),
    TELUGU("te", "తెలుగు", '\u0C00'..'\u0C7F', "సరే, ఇక నుంచి మనం తెలుగులో మాట్లాడుకుందాం."),
    TAMIL("ta", "தமிழ்", '\u0B80'..'\u0BFF', "சரி, இனி நாம் தமிழில் பேசலாம்."),
    KANNADA("kn", "ಕನ್ನಡ", '\u0C80'..'\u0CFF', "ಸರಿ, ಇನ್ನು ನಾವು ಕನ್ನಡದಲ್ಲಿ ಮಾತನಾಡೋಣ."),
    MALAYALAM("ml", "മലയാളം", '\u0D00'..'\u0D7F', "ശരി, ഇനി നമുക്ക് മലയാളത്തിൽ സംസാരിക്കാം."),
    BENGALI("bn", "বাংলা", '\u0980'..'\u09FF', "ঠিক আছে, এখন থেকে আমরা বাংলায় কথা বলব।"),
    MARATHI("mr", "मराठी", null, "ठीक आहे, आता आपण मराठीत बोलूया."),
    GUJARATI("gu", "ગુજરાતી", '\u0A80'..'\u0AFF', "બરાબર, હવેથી આપણે ગુજરાતીમાં વાત કરીશું.");

    companion object {
        private const val KEY = "speak_language"

        /** What the person chose to speak, or null for whatever the phone is set to. */
        fun chosen(context: Context): Tongue? {
            val code = context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).getString(KEY, "").orEmpty()
            return entries.firstOrNull { it.code == code }
        }

        fun choose(context: Context, tongue: Tongue?) =
            context.getSharedPreferences("orvima_daemon", Context.MODE_PRIVATE).edit().putString(KEY, tongue?.code.orEmpty()).apply()

        /** The language of [text], told by its letters. A name in English letters inside a Telugu sentence changes nothing. */
        fun of(text: String): Tongue {
            val most = entries.maxBy { t -> t.letters?.let { range -> text.count { it in range } } ?: 0 }
            if (most.letters == null || text.none { it in most.letters }) return ENGLISH
            return if (most == HINDI && marathi.containsMatchIn(text) && !text.contains("है")) MARATHI else most
        }

        private val marathi = Regex("(?:^|\\s)(?:आहे|आहेत|आणि|नाही|तुम्ही|आता|काय|झाले)(?=[\\s।.,?!]|$)")

        /** Tells the phone's recogniser what to expect. Left alone it hears everything as the phone's own language. */
        fun listen(context: Context, how: Intent): Intent {
            val chosen = chosen(context)
            if (chosen != null) {
                how.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "${chosen.code}-IN").putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "${chosen.code}-IN")
            } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                how.putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_DETECTION, true)
                    .putStringArrayListExtra(RecognizerIntent.EXTRA_LANGUAGE_DETECTION_ALLOWED_LANGUAGES, ArrayList(listOf("en-IN", "hi-IN", "te-IN")))
                    .putExtra(RecognizerIntent.EXTRA_ENABLE_LANGUAGE_SWITCH, RecognizerIntent.LANGUAGE_SWITCH_QUICK_RESPONSE)
            }
            return how
        }

        // ------------------------------------------------ what is asked for --

        private val names = mapOf(
            "ಯೂಟ್ಯೂಬ್|यूट्यूब|యూట్యూబ్|యూట్యూబ్‌" to "YouTube", "ವಾಟ್ಸಾಪ್|ವಾಟ್ಸಪ್|ವಾಟ್ಸ್ಆಪ್|व्हाट्सएप|वॉट्सऐप|व्हाट्सऐप|వాట్సాప్|వాట్సప్" to "WhatsApp", "ಇನ್ಸ್ಟಾಗ್ರಾಮ್|ಇನ್‌ಸ್ಟಾಗ್ರಾಮ್|ಇನ್ಸ್ಟಾಗ್ರಾಂ|इंस्टाग्राम|ఇన్‌స్టాగ్రామ్|ఇన్స్టాగ్రామ్" to "Instagram",
            "गूगल|గూగుల్" to "Google", "मैप्स|मैप|మ్యాప్స్|మ్యాప్" to "Maps", "क्रोम|క్రోమ్" to "Chrome", "कैमरा|కెమెరా" to "Camera", "सेटिंग्स|सेटिंग|సెట్టింగ్స్" to "Settings",
            "फेसबुक|ఫేస్‌బుక్|ఫేస్బుక్" to "Facebook", "स्पॉटिफाई|స్పాటిఫై" to "Spotify", "जीमेल|జీమెయిల్" to "Gmail", "अमेज़न|अमेज़ॅन|అమెజాన్" to "Amazon",
        ).mapKeys { Regex(it.key) }
        private val open = Regex("^(.{2,40}?)\\s+(?:को\\s+)?(?:खोलो|खोल दो|खोलिए|खोल|ओपन करो|kholo|khol do|open karo|open kar do|ఓపెన్ చెయ్యి|ఓపెన్ చేయి|ఓపెన్ చేయండి|ఓపెన్ చేసి చూపగలరా|ఓపెన్ చేయగలరా|ఓపెన్ చేస్తారా|ಓಪನ್ ಮಾಡಿ|ಓಪನ್ ಮಾಡು|ತೆರೆಯಿರಿ|ತೆರೆ|open maadi|open madi|తెరువు|తెరవండి|తెరవు|open chey(?:yi|i|andi)?|teruvu)[।.!\\s]*$", RegexOption.IGNORE_CASE)
        private val play = Regex("^(.{2,60}?)\\s+(?:चलाओ|चला दो|चलाइए|बजाओ|बजा दो|सुनाओ|प्ले करो|chalao|chala do|bajao|baja do|sunao|play karo|ప్లే చెయ్యి|ప్లే చేయి|ప్లే చేయండి|పెట్టు|పెట్టండి|వినిపించు|play chey(?:yi|i|andi)?|pettu)[।.!\\s]*$", RegexOption.IGNORE_CASE)
        private val music = Regex("(?:गाने|गाना|संगीत|गीत|పాటలు|పాట|సంగీతం|gaane|gane|gaana|patalu|paatalu|pata)", RegexOption.IGNORE_CASE)
        private val spoken = mapOf(
            "तेलुगु|తెలుగు|telugu" to "Telugu", "हिंदी|हिन्दी|హిందీ|hindi" to "Hindi", "तमिल|తమిళ|tamil" to "Tamil", "कन्नड़|కన్నడ|kannada" to "Kannada",
        ).mapKeys { Regex(it.key, RegexOption.IGNORE_CASE) }
        private val languages = mapOf(
            "english" to ENGLISH, "अंग्रेज़ी" to ENGLISH, "अंग्रेजी" to ENGLISH, "ఇంగ్లీష్" to ENGLISH, "hindi" to HINDI, "हिंदी" to HINDI, "हिन्दी" to HINDI, "హిందీ" to HINDI,
            "telugu" to TELUGU, "తెలుగు" to TELUGU, "तेलुगु" to TELUGU, "तेलुगू" to TELUGU, "ತೆಲುಗು" to TELUGU, "ಹಿಂದಿ" to HINDI, "ಇಂಗ್ಲಿಷ್" to ENGLISH, "तमिल" to TAMIL, "తమిళం" to TAMIL, "tamil" to TAMIL, "தமிழ்" to TAMIL, "kannada" to KANNADA, "ಕನ್ನಡ" to KANNADA, "కన్నడ" to KANNADA, "कन्नड़" to KANNADA,
            "malayalam" to MALAYALAM, "മലയാളം" to MALAYALAM, "bengali" to BENGALI, "বাংলা" to BENGALI, "marathi" to MARATHI, "मराठी" to MARATHI, "gujarati" to GUJARATI, "ગુજરાતી" to GUJARATI,
        )
        private val romanJob = Regex("\\b(?:kholo|khol do|chalao|chala do|bajao|baja do|sunao|karo|kar do|kardo|dikhao|bhejo|bhej do|batao|lagao|cheyyi|cheyi|cheyyandi|cheyandi|teruvu|pettu|pampinchu|pampu|chupinchu|cheppu)\\b", RegexOption.IGNORE_CASE)

        /** It isn't said in English, so it has to be understood before it is sorted. */
        fun foreign(text: String) = of(text) != ENGLISH || romanJob.containsMatchIn(text) || romanTalk(text)

        /** Hindi, Telugu or Kannada written with English letters, as the recogniser does when it expects English. */
        private fun romanTalk(text: String): Boolean {
            val words = text.lowercase().split(Regex("[^a-z]+")).filter { it.isNotEmpty() }
            return words.count { it in romanWords }.let { it >= 2 || it == 1 && words.size <= 2 }
        }

        private val romanWords = (
            "kya kyun kyu kaun kaise kaisa kahan kab kitna kitne hai hain hoon tha thi aap aapka aapki aapko mera meri mujhe tum tumhara tumhe naam nahi nahin " +
                "haan accha acha namaste shukriya dhanyavaad chahiye sakte sakta sakti raha rahe rahi mein karte karta hota abhi aaj " +
                "enti emiti evaru ela ekkada eppudu enduku nuvvu neeku neevu meeru meeku naaku nenu peru perenti cheppandi unnav unnaru undi ledu avunu bagunnava telusu kavali " +
                "yenu enu yaaru hege elli yavaga yaake neenu neevu nimma nanna nanage hesaru hesarenu beku illa gottu maadu"
            ).split(' ').toSet()

        private val switch = Regex(
            "^(?:please |now |ok(?:ay)? |hey orvima |orvima )*(?:(?:speak|talk|answer|reply|change|switch)(?: to me| with me)?(?: in| to| into)? |(?:in|to) |let's (?:speak|talk) in |can you (?:speak|talk)(?: in)? )?" +
                "(NAMES)(?: language)?(?: please| now)?$|^(NAMES)\\s*(?:lo|mein|me|dalli|లో|लो|में|ದಲ್ಲಿ|ನಲ್ಲಿ)\\s*(?:matladu|matladandi|maatladu|baat karo|bolo|boliye|maatadu|maathadi|మాట్లాడు|మాట్లాడండి|बात करो|बोलो|बोलिए|ಮಾತಾಡು|ಮಾತನಾಡಿ|ಮಾತನಾಡು)?$"
                    .replace("NAMES", languages.keys.joinToString("|")),
            RegexOption.IGNORE_CASE,
        )

        /** "Telugu", or "speak in Kannada": the language to go on in. Null when something else is asked. */
        fun asked(text: String): Tongue? = switch.find(text.trim().trimEnd('.', '!', '?', '।').trim())
            ?.let { hit -> languages[hit.groupValues.drop(1).first { it.isNotEmpty() }.lowercase()] }

        /** The commonest requests, understood here at once, with no AI. Null for the rest. */
        fun quick(text: String): String? {
            val said = text.trim()
            play.find(said)?.let { hit ->
                val what = hit.groupValues[1].trim()
                if (music.containsMatchIn(what)) {
                    val left = music.replace(what, "").replace(Regex("\\b(?:कुछ|कोई|కొన్ని|ఏదైనా|kuch|koi|konni)\\b|कुछ|कोई|కొన్ని|ఏదైనా"), "").trim()
                    spoken.entries.firstOrNull { it.key.matches(left) }?.let { return "play ${it.value} songs" }
                    if (left.isEmpty()) return "play some music"
                }
            }
            open.find(said)?.let { hit ->
                val what = hit.groupValues[1].trim()
                val app = names.entries.firstOrNull { it.key.matches(what) }?.value ?: what.takeIf { of(it) == ENGLISH && ' ' !in it }
                if (app != null) return "open $app"
            }
            return null
        }

        /** The short things Orvima says after a job, in the language it was asked in. */
        fun answer(tongue: Tongue, said: String): String {
            val (kind, words) = replies.firstNotNullOfOrNull { (kind, form) -> form.find(said)?.let { kind to it.groupValues } } ?: return said
            return when (tongue) {
                HINDI -> when (kind) {
                    "open" -> "${words[1]} खोल दिया।"
                    "search" -> "${words[1]} पर “${words[2]}” खोज दिया।"
                    else -> "${words[1]} चला रहा हूँ।"
                }
                TELUGU -> when (kind) {
                    "open" -> "${words[1]} తెరిచాను."
                    "search" -> "${words[1]}లో “${words[2]}” వెతికాను."
                    else -> "${words[1]} ప్లే చేస్తున్నాను."
                }
                KANNADA -> when (kind) {
                    "open" -> "${words[1]} ತೆರೆದಿದ್ದೇನೆ."
                    "search" -> "${words[1]} ನಲ್ಲಿ “${words[2]}” ಹುಡುಕಿದ್ದೇನೆ."
                    else -> "${words[1]} ಪ್ಲೇ ಮಾಡುತ್ತಿದ್ದೇನೆ."
                }
                TAMIL -> when (kind) {
                    "open" -> "${words[1]} திறந்துவிட்டேன்."
                    "search" -> "${words[1]} இல் “${words[2]}” தேடினேன்."
                    else -> "${words[1]} இயக்குகிறேன்."
                }
                else -> said
            }
        }

        private val replies = listOf("open" to Regex("^Opened ([^.]+)\\.$"), "search" to Regex("^Searched (.+) for “(.+)”\\.$"), "play" to Regex("^Playing (.+)\\.$"))
    }
}

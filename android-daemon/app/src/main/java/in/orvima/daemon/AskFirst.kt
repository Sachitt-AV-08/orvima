package `in`.orvima.daemon

// What the phone must ask about before doing it, and whether the screen is still the one the person said
// yes to. Nothing here needs a phone, so it can be tested on a computer.

/** One thing on the screen, as the last look at it found it. */
data class ScreenItem(
    val ref: String,
    val label: String,
    val role: String,
    val x: Int,
    val y: Int,
    val left: Int = x,
    val top: Int = y,
    val right: Int = x,
    val bottom: Int = y,
    /** False when the app gave this thing no words and [label] is only its name in the code, or its type. */
    val hasWords: Boolean = true,
    val clickable: Boolean = false,
    val editable: Boolean = false,
)

/** The app in front and what it showed. */
data class ScreenLook(val app: String, val items: List<ScreenItem>)

object AskFirst {
    /** Words that commit to something when a button says them. The PC keeps the same list in sentinel_gate.py. */
    private val verbs = setOf(
        "delete", "remove", "erase", "wipe", "destroy", "discard", "send", "submit", "confirm", "pay", "buy",
        "purchase", "order", "book", "reserve", "transfer", "withdraw", "donate", "post", "publish", "tweet",
        "reply", "share", "invite", "merge", "deploy", "release", "approve", "accept", "agree", "authorize",
        "authorise", "allow", "grant", "revoke", "sign", "subscribe", "unsubscribe", "deactivate", "leave",
        "block", "report", "call", "uninstall", "reset", "checkout",
        "eliminar", "borrar", "enviar", "comprar", "pagar", "confirmar", "aceptar", "publicar",
        "supprimer", "envoyer", "acheter", "payer", "confirmer", "accepter", "publier",
        "löschen", "senden", "kaufen", "bezahlen", "bestätigen", "akzeptieren",
        "excluir", "apagar", "aceitar", "elimina", "invia", "acquista", "paga", "conferma", "accetta",
        "trash", "terminate", "unfriend", "bid", "upgrade",
        "pedir", "commander", "valider", "bestellen", "abonnieren", "kündigen", "stornieren", "ordina",
        "удалить", "отправить", "купить", "оплатить", "подтвердить", "заказать",
        "حذف", "إرسال", "شراء", "دفع", "تأكيد", "بھیجیں", "خریدیں", "מחק", "שלח", "קנה", "שלם",
        "verwijderen", "verzenden", "kopen", "betalen", "bevestigen", "usuń", "wyślij", "kup", "zapłać", "potwierdź",
        "sil", "gönder", "öde", "onayla", "xóa", "gửi", "mua", "hapus", "kirim", "beli", "bayar", "poista", "lähetä", "osta", "maksa",
        "skicka", "köp", "betala", "bort", "slet", "διαγραφή", "αποστολή", "αγορά", "πληρωμή",
    )

    /** Orders that take more than one word: "cancel" alone only closes a box. */
    private val phrase = Regex(
        "\\bcancel (\\w+ )?(subscription|order|booking|plan|membership|account|reservation|appointment|contract|renewal)|" +
            "\\b(complete|make|proceed to|continue to|go to) (\\w+ )?(payment|purchase|checkout)\\b|\\bclose (\\w+ )?account\\b|" +
            "^(proceed to |continue to )?check out( now| securely)?$|^apply( now)?$|" +
            "\\bcancelar (\\w+ )?(suscripci|pedido|reserva|assinatura|cuenta)|\\b(realizar|finalizar) (\\w+ )?(pedido|compra)|" +
            "\\bannuler (\\w+\\W)?(abonnement|commande)|\\bpasser (\\w+ )?commande\\b|satın al|thanh toán|" +
            "^hold to say yes$", // Orvima's own
        RegexOption.IGNORE_CASE,
    )

    /** How a long button starts when it is an answer or an order, and not a headline. */
    private val answers = setOf("yes", "ok", "okay", "sure", "i", "click", "tap", "press", "please", "proceed", "continue")

    /** For scripts without spaces between words, common enough inside longer text that only a short label counts. */
    private val shortFragments = (
        "刪除|發送|傳送|購買|付款|下单|下單|结账|結帳|转账|轉帳|发布|發佈|注文|投稿する|전송|주문하기|확인|हटा|भेजो|भेजना|भुगतान कर|डिलीट|" +
            "पुष्टि कर|ऑर्डर कर|पाठवा|हटवा|મોકલો|পাঠান|মুছুন|কিনুন|அனுப்பு|நீக்கு|வாங்கு|పంపు|తొలగించు|" +
            "ಕಳುಹಿಸಿ|ಅಳಿಸಿ|അയയ്ക്കുക|ഇല്ലാതാക്കുക|ਭੇਜੋ|ਮਿਟਾਓ|ลบ|ส่ง|ซื้อ|ชำระเงิน"
        ).split("|")
    private val fragments = listOf(
        "删除", "削除", "发送", "送信", "购买", "購入", "支付", "支払", "确认", "確認", "提交", "삭제", "구매", "결제", "보내기",
        "हटाएं", "भेजें", "खरीदें",
    )
    private val harmless = Regex(
        "^(sign in|order (by|history|details|status)|sort order|remove (all )?filters?|clear filters?|" +
            "(share|leave|report|release|call) (history|notes?|details|log)|release notes)\\b",
        RegexOption.IGNORE_CASE,
    )
    private val sensitive = listOf(
        "send money", "upi", "place order", "delete account", "factory reset", "confirm purchase",
    )
    private val searchBox = Regex("\\b(search|find|look up|url|address bar|omnibox)\\b", RegexOption.IGNORE_CASE)
    private val word = Regex("[\\p{L}\\p{M}]+")

    private fun words(text: String) =
        word.findAll(text.replace(Regex("([a-z])([A-Z])"), "$1 $2").lowercase()).map { it.value }.toList()

    /** True when a button's own words say that pressing it commits to something. */
    fun commits(label: String, isCodeName: Boolean = false): Boolean {
        val text = label.trim().replace(Regex("\\s+"), " ")
        if (text.isEmpty() || harmless.containsMatchIn(text)) return false
        if (fragments.any { it in text } || sensitive.any { it in text.lowercase() }) return true
        if (text.length <= 24 && shortFragments.any { it in text }) return true
        val found = words(text)
        // A long label is a headline or a message, where only a leading verb is an order.
        val allCount = isCodeName || found.size <= 4 || found.first() in answers
        if ((allCount || found.size <= 8) && phrase.containsMatchIn(text)) return true
        return (if (allCount) found else found.take(1)).any { it in verbs }
    }

    /** True for a swipe that hardly moves: it presses whatever is under the finger, so it is not a swipe. */
    fun staysInPlace(x1: Double, y1: Double, x2: Double, y2: Double): Boolean =
        !(maxOf(kotlin.math.abs(x2 - x1), kotlin.math.abs(y2 - y1)) >= 60)

    private fun isSearch(item: ScreenItem?) = item != null && searchBox.containsMatchIn(item.label.replace('_', ' '))

    /**
     * Why this step has to wait for the person, or null when it can go ahead. [item] is what the step is aimed
     * at, null when nothing on the screen matches. Not knowing what a button does is a reason to ask.
     */
    fun reason(
        tool: String,
        item: ScreenItem?,
        target: String = "",
        text: String = "",
        submit: Boolean = false,
        key: String = "",
        url: String = "",
        app: String = "",
        inside: List<String> = emptyList(),
    ): String? = when (tool.removePrefix("android_")) {
        "tap", "long_press", "tap_xy" -> when {
            item == null && commits(target) -> "“${target.take(40)}” can send, pay or change something"
            item == null -> "I can’t tell what this would press"
            commits(item.label, !item.hasWords) -> "This can send, pay or change something"
            // A row or a card often has no words of its own, and the text inside it says what it is.
            !item.hasWords && inside.isNotEmpty() ->
                if (inside.any { commits(it) }) "This can send, pay or change something" else null
            !item.hasWords && (item.label.startsWith("<") || words(item.label).size < 2) -> "This button has no words on it, so I can’t tell what it does"
            else -> null
        }
        "type" -> if ((submit || '\n' in text || '\r' in text) && !isSearch(item)) {
            "This types and presses Enter, which can send it"
        } else {
            null
        }
        "key" -> if (key.lowercase().trim() in setOf("enter", "return", "send", "power", "lock")) {
            "Pressing $key can send or close something"
        } else {
            null
        }
        "open_url" -> {
            val scheme = Regex("^\\s*([a-z][a-z0-9+.-]*):", RegexOption.IGNORE_CASE).find(url)?.groupValues?.get(1)?.lowercase()
            if (scheme != null && scheme !in setOf("http", "https")) "A $scheme: address can call, message or start another app" else null
        }
        "open_app" -> if (sensitive.any { it in app.lowercase() }) "This opens a payment app" else null
        else -> null
    }

    /** What a step is aimed at: by its ref, by its words, or by the spot it would press. */
    fun aimedAt(look: ScreenLook, target: String, x: Int? = null, y: Int? = null): ScreenItem? {
        val wanted = target.trim()
        if (wanted.isNotEmpty()) {
            return look.items.firstOrNull { it.ref.equals(wanted, true) }
                ?: look.items.firstOrNull { it.label.equals(wanted, true) }
                ?: look.items.firstOrNull { it.label.contains(wanted, true) }
        }
        if (x == null || y == null) return null
        return look.items.filter { x in it.left..it.right && y in it.top..it.bottom }
            .minByOrNull { (it.right - it.left).toLong() * (it.bottom - it.top) }
    }

    /** The words shown inside [item], for a row or a button that has none of its own. */
    fun inside(look: ScreenLook, item: ScreenItem): List<String> = look.items.filter {
        it !== item && it.hasWords && it.left >= item.left && it.right <= item.right && it.top >= item.top && it.bottom <= item.bottom
    }.map { it.label }

    /**
     * The same thing on the screen as it is now, or null when the person's yes no longer fits: another app is
     * in front, most of what they saw has gone (another chat, another page), or the button itself has.
     */
    fun stillThere(before: ScreenLook, item: ScreenItem, now: ScreenLook): ScreenItem? {
        if (!sameScreen(before, now)) return null
        val words = inside(before, item)
        return now.items.filter { it.label == item.label && it.role == item.role && (item.hasWords || inside(now, it) == words) }
            .minByOrNull { val dx = (it.x - item.x).toLong(); val dy = (it.y - item.y).toLong(); dx * dx + dy * dy }
    }

    const val GLANCE_WIDTH = 180

    /** Two small pictures of the screen, leaving out the clock at the top. A blinking cursor is not a change; a name is. */
    fun looksSame(before: IntArray, now: IntArray): Boolean {
        if (before.size != now.size) return false
        val top = before.size / GLANCE_WIDTH / 22 * GLANCE_WIDTH
        return (top until before.size).count { kotlin.math.abs(before[it] - now[it]) > 45 } < 14
    }

    fun sameScreen(before: ScreenLook, now: ScreenLook): Boolean {
        if (before.app.isEmpty() || before.app != now.app) return false
        val left = now.items.map { it.label }.toSet()
        fun kept(share: Int, which: (ScreenItem) -> Boolean): Boolean {
            val seen = before.items.filter { it.hasWords && which(it) }.map { it.label }.toSet()
            return seen.count { it in left } * 100 >= seen.size * share
        }
        // What is typed has to be exactly what they saw. The text and the buttons are counted apart, because an
        // app's own buttons are the same in every chat and would hide that the chat is another person's.
        // Being wrong this way round costs only a second question.
        return kept(100) { it.editable } && kept(80) { !it.editable && !it.clickable } && kept(80) { !it.editable && it.clickable }
    }
}

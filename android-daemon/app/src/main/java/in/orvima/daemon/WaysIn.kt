package `in`.orvima.daemon

import android.app.PendingIntent
import android.app.StatusBarManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.Build
import android.service.quicksettings.TileService
import java.util.UUID

/** How the app may be opened, and on which screen. */
object WaysIn {
    /** Any app may open Orvima. Only Orvima itself knows this, and it changes each time the app starts. */
    val pass: String = UUID.randomUUID().toString()

    /** The Voice screen listens as soon as it opens, so nobody else can ask for it. */
    fun tab(asked: String?, shown: String?): String = when (asked) {
        "voice" -> if (shown == pass) "voice" else "chat"
        "phone" -> "phone"
        "settings" -> "settings"
        else -> "chat"
    }

    /** The screen after it is made again: the one that [was] open. A call only starts again if it was asked for. */
    fun back(was: String?, asked: String?, shown: String?): String = if (was == null || was == "voice") tab(asked, shown) else tab(was, null)

    fun open(context: Context, tab: String, type: Boolean = false): Intent = Intent(context, MainActivity::class.java)
        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        .putExtra("tab", tab).putExtra("type", type).putExtra("pass", pass)

    /** Android asks the person whether to add the button. Older phones have it under the panel's own pencil. */
    fun offerTile(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < 33) return false
        context.getSystemService(StatusBarManager::class.java).requestAddTileService(
            ComponentName(context, OrvimaTile::class.java), "Orvima",
            Icon.createWithResource(context, R.drawable.ic_tile), context.mainExecutor,
        ) {}
        return true
    }
}

/** A button in the panel you pull down from the top. It opens the chat, ready to type, from any app. */
class OrvimaTile : TileService() {
    override fun onClick() {
        val go = WaysIn.open(this, "chat", type = true)
        if (Build.VERSION.SDK_INT >= 34) {
            startActivityAndCollapse(PendingIntent.getActivity(
                this, 71, go, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            ))
        } else {
            @Suppress("DEPRECATION", "StartActivityAndCollapseDeprecated")
            startActivityAndCollapse(go)
        }
    }
}

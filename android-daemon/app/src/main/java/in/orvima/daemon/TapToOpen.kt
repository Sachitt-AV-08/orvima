package `in`.orvima.daemon

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import org.json.JSONObject

/**
 * The computer wants something opened on this phone, and Orvima may not press things here. Android doesn't let an app
 * open another from the background, and it shouldn't: a notification says what it is, and the person's tap opens it.
 */
object TapToOpen {
    private const val CHANNEL = "orvima_open"
    private const val ID = 4850

    /** A web page only. A link of another kind can make an app do something by itself. */
    fun page(url: String) = url.trim().takeIf { Regex("https?://[^\\s/?#@]+([/?#]\\S*)?", RegexOption.IGNORE_CASE).matches(it) }

    fun show(context: Context, action: String, params: JSONObject): JSONObject {
        val manager = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val (open, what) = if (action == "open_url") {
            val page = page(params.optString("url")) ?: return no("only web pages can be opened")
            Intent(Intent.ACTION_VIEW, Uri.parse(page)) to Uri.parse(page).host.orEmpty()
        } else {
            val asked = params.optString("package_or_name", params.optString("app", "")).trim()
            val found = Apps.find(context, asked) ?: return no("no app called ${asked.take(40)} on this phone")
            val start = context.packageManager.getLaunchIntentForPackage(found) ?: return no("${asked.take(40)} can't be opened")
            start to asked.substringAfterLast('.').take(40)
        }
        if (!manager.areNotificationsEnabled()) return no("notifications are off for Orvima on this phone, so it can't ask its owner to open anything")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(NotificationChannel(CHANNEL, "Things your computer wants to open", NotificationManager.IMPORTANCE_HIGH))
        }
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(context, CHANNEL)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(context).setPriority(Notification.PRIORITY_HIGH)
        }
        manager.notify(
            ID,
            builder.setSmallIcon(R.drawable.ic_tile).setContentTitle("Open $what?").setContentText("Your computer asks. Tap to open it.")
                .setContentIntent(PendingIntent.getActivity(context, 41, open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), flags))
                .setAutoCancel(true).build(),
        )
        return JSONObject().put("ok", true).put("opened", false).put("note", "a notification on the phone asks its owner to tap to open it. It is not open yet.")
    }

    private fun no(why: String) = JSONObject().put("ok", false).put("error", why)
}

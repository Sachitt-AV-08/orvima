package `in`.orvima.daemon

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.CopyOnWriteArrayList

class OrvimaNotificationService : NotificationListenerService() {

    companion object {
        @Volatile
        var instance: OrvimaNotificationService? = null

        val recent = CopyOnWriteArrayList<JSONObject>()

        fun snapshotJson(limit: Int = 25): JSONObject {
            val svc = instance
            val arr = JSONArray()
            if (svc != null) {
                try {
                    val active = svc.activeNotifications ?: emptyArray()
                    for (sbn in active.take(limit)) {
                        arr.put(serialize(sbn))
                    }
                    return JSONObject()
                        .put("ok", true)
                        .put("listener_connected", true)
                        .put("count", arr.length())
                        .put("notifications", arr)
                } catch (_: Exception) {
                }
            }
            for (item in recent.takeLast(limit).reversed()) {
                arr.put(item)
            }
            return JSONObject()
                .put("ok", svc != null)
                .put("listener_connected", svc != null)
                .put("count", arr.length())
                .put("notifications", arr)
                .apply {
                    if (svc == null) put("hint", "Enable Notification Reader in Settings to let AI read live notifications.")
                }
        }

        private fun serialize(sbn: StatusBarNotification): JSONObject {
            val extras = sbn.notification?.extras
            val title = extras?.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: ""
            val text = extras?.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()
                ?: extras?.getCharSequence(Notification.EXTRA_TEXT)?.toString()
                ?: ""
            return JSONObject()
                .put("key", sbn.key)
                .put("package", sbn.packageName ?: "")
                .put("title", title.take(120))
                .put("text", text.take(280))
                .put("post_time", sbn.postTime)
        }
    }

    override fun onListenerConnected() {
        super.onListenerConnected()
        instance = this
    }

    override fun onListenerDisconnected() {
        instance = null
        super.onListenerDisconnected()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        if (sbn == null) return
        val serialized = serialize(sbn)
        recent.add(serialized)
        while (recent.size > 40) {
            recent.removeAt(0)
        }
    }

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }
}

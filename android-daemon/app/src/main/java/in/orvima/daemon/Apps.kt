package `in`.orvima.daemon

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri

/** Opening apps and links the ordinary way, which any app may do from its own screen. */
object Apps {
    /** The package of the app a person means by [name], or null. */
    fun find(context: Context, name: String): String? {
        val q = name.trim()
        val pm = context.packageManager
        val infos = pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
        val found = infos.firstOrNull { it.activityInfo.packageName.equals(q, ignoreCase = true) }
            ?: infos.firstOrNull { it.loadLabel(pm).toString().trim().equals(q, ignoreCase = true) }
            ?: infos.firstOrNull { it.activityInfo.packageName.substringAfterLast('.').equals(q, ignoreCase = true) }
            ?: infos.filter { it.activityInfo.packageName.contains(q, ignoreCase = true) || it.loadLabel(pm).toString().contains(q, ignoreCase = true) }
                .minByOrNull { it.loadLabel(pm).toString().length }
        return found?.activityInfo?.packageName
    }

    /** What the apps on this phone are called. */
    fun names(context: Context): List<String> {
        val pm = context.packageManager
        return pm.queryIntentActivities(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER), 0)
            .filter { it.activityInfo.packageName != context.packageName }.map { it.loadLabel(pm).toString().trim() }.distinct()
    }

    fun open(context: Context, name: String): Boolean {
        val launch = find(context, name)?.let { context.packageManager.getLaunchIntentForPackage(it) } ?: return false
        return go(context, launch)
    }

    /** Opens it in [app] when that is named and can, and otherwise wherever the person usually opens links. */
    fun link(context: Context, url: String, app: String = ""): Boolean {
        val view = Intent(Intent.ACTION_VIEW, Uri.parse(url))
        val there = if (app.isEmpty()) null else find(context, app)
        return there != null && go(context, Intent(view).setPackage(there)) || go(context, view)
    }

    private fun go(context: Context, intent: Intent) = try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        true
    } catch (_: ActivityNotFoundException) {
        false
    }
}

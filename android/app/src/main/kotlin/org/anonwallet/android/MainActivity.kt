package org.anonwallet.android

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowInsetsControllerCompat
import org.anonwallet.android.core.Phase
import org.anonwallet.android.core.WalletController
import org.anonwallet.android.ui.AnonTheme
import org.anonwallet.android.ui.BackupScreen
import org.anonwallet.android.ui.MainScreen
import org.anonwallet.android.ui.UnlockScreen
import org.anonwallet.android.ui.WelcomeScreen

class MainActivity : ComponentActivity() {
    private lateinit var controller: WalletController

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Block screenshots and recent-app previews of wallet data.
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        controller = (application as AnonApp).controller
        setContent {
            val dark = controller.darkTheme
            AnonTheme(darkTheme = dark) {
                val colors = MaterialTheme.colorScheme
                val view = LocalView.current
                SideEffect {
                    window.statusBarColor = colors.background.toArgb()
                    window.navigationBarColor = colors.surface.toArgb()
                    WindowInsetsControllerCompat(window, view).apply {
                        isAppearanceLightStatusBars = !dark
                        isAppearanceLightNavigationBars = !dark
                    }
                }
                when (controller.phase) {
                    Phase.SETUP -> WelcomeScreen(controller)
                    Phase.LOCKED -> UnlockScreen(controller)
                    Phase.NEEDS_BACKUP -> BackupScreen(controller)
                    Phase.READY -> MainScreen(controller)
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        controller.onAppForeground()
    }

    override fun onPause() {
        super.onPause()
        if (!isChangingConfigurations) controller.onAppPaused()
    }

    override fun onStop() {
        super.onStop()
        // Lock the UI when the app leaves the foreground. If background sync
        // is enabled and the wallet still has blocks to scan, the session stays
        // alive behind the lock screen under a foreground service notification.
        if (!isChangingConfigurations) controller.onAppStopped()
    }
}

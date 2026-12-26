package org.anonwallet.android

import android.app.Application
import im.molly.monero.sdk.isIsolatedProcess
import org.anonwallet.android.core.WalletController

class AnonApp : Application() {
    lateinit var controller: WalletController
        private set

    override fun onCreate() {
        super.onCreate()
        // The SDK wallet engine runs in a separate isolated process. That process
        // must not touch the app's own controller, preferences or wallet files.
        if (isIsolatedProcess()) return
        controller = WalletController(this)
    }
}

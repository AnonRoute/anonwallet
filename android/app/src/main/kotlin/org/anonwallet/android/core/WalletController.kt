package org.anonwallet.android.core

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import im.molly.monero.sdk.AccountAddress
import im.molly.monero.sdk.FeePriority
import im.molly.monero.sdk.Ledger
import im.molly.monero.sdk.MoneroAmount
import im.molly.monero.sdk.MoneroNetwork
import im.molly.monero.sdk.MoneroNodeClient
import im.molly.monero.sdk.MoneroWallet
import im.molly.monero.sdk.PaymentDetail
import im.molly.monero.sdk.PaymentRequest
import im.molly.monero.sdk.PendingTransfer
import im.molly.monero.sdk.PublicAddress
import im.molly.monero.sdk.RemoteNode
import im.molly.monero.sdk.RestorePoint
import im.molly.monero.sdk.SecretKey
import im.molly.monero.sdk.WalletProvider
import im.molly.monero.sdk.loadbalancer.FirstRule
import im.molly.monero.sdk.mnemonics.MoneroMnemonic
import im.molly.monero.sdk.service.SandboxedWalletService
import org.anonwallet.android.BackgroundSyncService
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.InetSocketAddress
import java.net.InetSocketAddress as SocketAddress
import java.net.Proxy
import java.net.Socket
import java.time.Instant
import java.time.LocalDate
import java.util.concurrent.TimeUnit
import javax.crypto.AEADBadTagException

enum class Phase { SETUP, LOCKED, NEEDS_BACKUP, READY }

data class NodeTestResult(val success: Boolean, val height: Int = 0, val latencyMs: Long = 0, val message: String = "")

data class SyncStatus(
    val percent: Float,
    val label: String,
    val reachable: Boolean?,
)

class WalletController(private val appContext: Context) {

    private val prefs: SharedPreferences =
        appContext.getSharedPreferences("anonwallet_public", Context.MODE_PRIVATE)

    val vaultStore = VaultStore(File(appContext.filesDir, "secure"))
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    // ---- observable app state ----
    var phase by mutableStateOf(Phase.SETUP)
        private set
    var busy by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
    var notice by mutableStateOf<String?>(null)
    var walletName by mutableStateOf("")
    var ledger by mutableStateOf<Ledger?>(null)
        private set
    var chainHeight by mutableStateOf(0)
        private set
    var nodeTargetHeight by mutableStateOf(0)
        private set
    var nodeReachable by mutableStateOf<Boolean?>(null)
        private set
    var refreshing by mutableStateOf(false)
        private set
    var refreshError by mutableStateOf<String?>(null)
        private set
    var node by mutableStateOf(DefaultNodes.default)
        private set
    var useTor by mutableStateOf(false)
        private set
    var darkTheme by mutableStateOf(true)
        private set
    var verified by mutableStateOf(false)
        private set
    var invoices by mutableStateOf<List<Invoice>>(emptyList())
        private set
    var labels by mutableStateOf<Map<String, String>>(emptyMap())
        private set
    var seedWords by mutableStateOf<List<String>>(emptyList())
        private set
    var torAvailable by mutableStateOf<Boolean?>(null)
        private set
    var swapOrderId by mutableStateOf("")
        private set
    var backgroundSync by mutableStateOf(true)
        private set
    var backgroundSyncing by mutableStateOf(false)
        private set

    // ---- private session state ----
    private var provider: WalletProvider? = null
    private val providerMutex = Mutex()
    private var wallet: MoneroWallet? = null
    private var walletDataStore: EncryptedWalletDataStore? = null
    private var seedPhrase: String = ""
    private var key: ByteArray? = null
    private var salt: ByteArray? = null
    private val nodeFlow = kotlinx.coroutines.flow.MutableStateFlow<List<RemoteNode>>(emptyList())
    private var ledgerJob: Job? = null
    private var refreshJob: Job? = null
    private var saveJob: Job? = null
    private var nodePollJob: Job? = null
    private var recovering = false
    private var appInForeground = true
    private val saveMutex = Mutex()
    private val refreshRequests = Channel<Unit>(Channel.CONFLATED)

    init {
        walletName = prefs.getString("wallet_name", "").orEmpty()
        val host = prefs.getString("node_host", null)
        val port = prefs.getInt("node_port", 0)
        node = if (!host.isNullOrBlank() && port > 0) {
            DefaultNodes.curated.firstOrNull { it.host == host && it.port == port }
                ?: Node("custom", "Custom node", host, port, host.endsWith(".onion"))
        } else {
            DefaultNodes.default
        }
        useTor = prefs.getBoolean("use_tor", false)
        darkTheme = prefs.getBoolean("theme_dark", true)
        swapOrderId = prefs.getString("swap_order_id", "").orEmpty()
        backgroundSync = prefs.getBoolean("background_sync", true)
        nodeFlow.value = listOf(node.toRemoteNode())
        phase = if (vaultStore.exists()) Phase.LOCKED else Phase.SETUP
        if (phase == Phase.LOCKED && walletName.isBlank()) walletName = "My wallet"
    }

    // ------------------------------------------------------------------ helpers

    private fun Node.toRemoteNode() = RemoteNode(url = url, network = MoneroNetwork.Mainnet)

    private fun buildHttpClient(tor: Boolean = useTor): OkHttpClient {
        val builder = OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(15, TimeUnit.SECONDS)
            .writeTimeout(10, TimeUnit.SECONDS)
            .callTimeout(25, TimeUnit.SECONDS)
        if (tor) {
            builder.proxy(Proxy(Proxy.Type.SOCKS, InetSocketAddress("127.0.0.1", 9050)))
        }
        return builder.build()
    }

    private fun buildNodeClient(): MoneroNodeClient = MoneroNodeClient.create(
        network = MoneroNetwork.Mainnet,
        remoteNodes = nodeFlow,
        loadBalancerRule = FirstRule,
        httpClient = buildHttpClient(),
    )

    private suspend fun getProvider(): WalletProvider {
        provider?.let { return it }
        return providerMutex.withLock {
            provider ?: SandboxedWalletService.connect(appContext).also { provider = it }
        }
    }

    private fun seedWordsOf(phrase: String): List<String> =
        phrase.trim().split(Regex("\\s+")).filter { it.isNotBlank() }

    private fun friendlyError(t: Throwable): String {
        val raw = t.message?.trim().orEmpty()
        val lower = raw.lowercase()
        return when {
            t is AEADBadTagException || lower.contains("aead") || lower.contains("tag mismatch") -> "Wrong password"
            t is WalletProvider.ServiceNotBoundException -> "Could not start the wallet engine. Try again."
            lower.contains("not enough money") || lower.contains("insufficient") || lower.contains("not enough unlocked") -> "Not enough spendable XMR"
            lower.contains("timeout") || lower.contains("timed out") || lower.contains("failed to connect") || lower.contains("unable to resolve") -> "Node unreachable — check the node or Tor settings"
            raw.isNotEmpty() -> raw.take(240)
            else -> "Something went wrong (${t.javaClass.simpleName})"
        }
    }

    private fun currentVaultData(): VaultData = VaultData(
        verified = verified,
        seed = seedPhrase,
        invoices = invoices.toMutableList(),
        labels = labels.toMutableMap(),
    )

    private fun persistVault() {
        val k = key ?: return
        val s = salt ?: return
        runCatching { vaultStore.write(s, k, currentVaultData()) }
    }

    private fun persistNode() {
        prefs.edit()
            .putString("node_host", node.host)
            .putInt("node_port", node.port)
            .putBoolean("use_tor", useTor)
            .putString("wallet_name", walletName)
            .putBoolean("theme_dark", darkTheme)
            .putBoolean("verified", verified)
            .apply()
    }

    private fun stopLoops() {
        ledgerJob?.cancel(); ledgerJob = null
        refreshJob?.cancel(); refreshJob = null
        saveJob?.cancel(); saveJob = null
        nodePollJob?.cancel(); nodePollJob = null
    }

    private fun startLoops() {
        stopLoops()
        ledgerJob = scope.launch {
            val w = wallet ?: return@launch
            try {
                w.ledger().collect { newLedger -> onLedger(newLedger) }
            } catch (ce: CancellationException) {
                throw ce
            } catch (_: Throwable) {
            }
        }
        startRefreshLoop()
        // Persist sync progress while a long refresh is running. wallet.save()
        // briefly pauses the native refresh, serializes the wallet and resumes it,
        // so locking the phone or switching nodes no longer loses scanned blocks.
        saveJob = scope.launch {
            while (isActive) {
                delay(6_000)
                if (refreshing && wallet != null) saveWalletQuietly()
            }
        }
        nodePollJob = scope.launch {
            while (isActive) {
                pollNodeInfo()
                delay(6_000)
            }
        }
    }

    private suspend fun saveWalletQuietly() {
        val w = wallet ?: return
        saveMutex.withLock {
            if (wallet !== w) return
            try {
                w.save()
            } catch (ce: CancellationException) {
                throw ce
            } catch (_: Throwable) {
            }
        }
    }

    private fun isBinderFailure(t: Throwable): Boolean {
        var current: Throwable? = t
        var depth = 0
        while (current != null && depth < 8) {
            if (current is android.os.DeadObjectException || current is android.os.RemoteException) return true
            if (current is WalletProvider.ServiceNotBoundException) return true
            val text = (current.message ?: "").lowercase()
            if (text.contains("dead object") || text.contains("binder") ||
                text.contains("service not bound") || text.contains("transaction failed") ||
                text.contains("remoteexception")
            ) return true
            current = current.cause
            depth++
        }
        return false
    }

    /**
     * Runs at most one refresh at a time. The native wallet aborts if refresh()
     * is entered twice concurrently, so node/Tor changes never cancel and
     * restart the loop: they just signal it, and the current attempt finishes
     * against the new node/client or times out quickly and retries.
     */
    private fun startRefreshLoop() {
        refreshJob = scope.launch {
            var waitMs = 0L
            while (isActive) {
                if (waitMs > 0) {
                    withTimeoutOrNull(waitMs) { refreshRequests.receive() }
                }
                val w = wallet ?: break
                refreshing = true
                var ok = false
                try {
                    val result = w.awaitRefresh()
                    ok = !result.isError()
                    if (ok) {
                        refreshError = null
                        saveWalletQuietly()
                        finishBackgroundSyncIfDone()
                    } else {
                        refreshError = "Node refresh failed — retrying"
                    }
                } catch (ce: CancellationException) {
                    refreshing = false
                    throw ce
                } catch (t: Throwable) {
                    refreshing = false
                    if (isBinderFailure(t)) {
                        refreshError = null
                        recoverWalletEngine()
                        return@launch
                    }
                    refreshError = friendlyError(t)
                }
                refreshing = false
                waitMs = if (ok) 10_000L else 3_000L
            }
        }
    }

    /** Reconnect the sandboxed wallet engine if its process died, without locking. */
    private fun recoverWalletEngine() {
        if (recovering) return
        recovering = true
        scope.launch {
            try {
                notice = "Wallet engine restarted — resuming sync…"
                refreshError = null
                stopLoops()
                val w = wallet
                wallet = null
                runCatching { w?.close() }
                runCatching { provider?.disconnect() }
                runCatching { provider?.close() }
                provider = null
                delay(1200)
                var lastError: Throwable? = null
                for (attempt in 0 until 4) {
                    val currentSalt = salt
                    if (key == null || currentSalt == null || phase != Phase.READY) break
                    try {
                        val store = EncryptedWalletDataStore(
                            vaultStore.walletFile, currentSalt, { key }, newFile = false,
                        )
                        walletDataStore = store
                        wallet = getProvider().openWallet(MoneroNetwork.Mainnet, store, buildNodeClient())
                        lastError = null
                        startLoops()
                        break
                    } catch (ce: CancellationException) {
                        throw ce
                    } catch (t: Throwable) {
                        lastError = t
                        runCatching { provider?.disconnect() }
                        runCatching { provider?.close() }
                        provider = null
                        delay(1500L * (attempt + 1))
                    }
                }
                if (lastError != null && phase == Phase.READY) {
                    error = "Wallet engine could not restart: ${friendlyError(lastError)}"
                }
                delay(1200)
                notice = null
            } catch (ce: CancellationException) {
                throw ce
            } catch (t: Throwable) {
                error = "Wallet engine could not restart: ${friendlyError(t)}"
            } finally {
                recovering = false
            }
        }
    }

    private fun onLedger(newLedger: Ledger) {
        ledger = newLedger
        reconcileInvoices(newLedger)
    }

    private fun reconcileInvoices(current: Ledger): Boolean {
        val open = invoices
        if (open.isEmpty()) return false
        var changed = false
        val updated = open.toMutableList()
        for ((index, invoice) in updated.withIndex()) {
            if (invoice.status != "open" || invoice.amountAtomic <= 0) continue
            var received = 0L
            var firstTx = ""
            for (tx in current.transactions) {
                for (enote in tx.received) {
                    if (enote.owner.publicAddress.address == invoice.address) {
                        received += enote.amount.atomicUnits
                        if (firstTx.isEmpty()) firstTx = tx.txId
                    }
                }
            }
            if (received >= invoice.amountAtomic) {
                updated[index] = invoice.copy(
                    status = "paid",
                    paidAmountAtomic = received,
                    paidTxId = firstTx,
                    paidAt = System.currentTimeMillis(),
                )
                changed = true
            }
        }
        if (changed) {
            invoices = updated
            persistVault()
        }
        return changed
    }

    // -------------------------------------------------------------- onboarding

    suspend fun createWallet(name: String, password: String): Boolean {
        if (busy) return false
        if (vaultStore.exists()) {
            error = "A wallet already exists on this device"
            return false
        }
        busy = true
        error = null
        val cleanName = name.trim().ifEmpty { "My wallet" }
        var createdFile = false
        return try {
            val newSalt = Crypto.randomBytes(Crypto.SALT_SIZE)
            val newKey = withContext(Dispatchers.Default) { Crypto.deriveKey(password.toCharArray(), newSalt) }
            key = newKey
            salt = newSalt
            val store = EncryptedWalletDataStore(
                file = vaultStore.walletFile,
                salt = newSalt,
                keyProvider = { key },
                newFile = true,
            )
            walletDataStore = store
            // Generate the spend-key entropy ourselves so the 25-word seed is shown
            // to the user before any funds can arrive; then create the wallet from it.
            val entropy = Crypto.randomBytes(32)
            val mnemonic = MoneroMnemonic.generateMnemonic(entropy)
            val words = try {
                mnemonic.map { String(it) }
            } finally {
                mnemonic.close()
            }
            val spendKey = SecretKey(entropy)
            val w = try {
                getProvider().restoreWallet(
                    network = MoneroNetwork.Mainnet,
                    dataStore = store,
                    client = buildNodeClient(),
                    secretSpendKey = spendKey,
                    restorePoint = RestorePoint.creationTime(Instant.now()),
                )
            } finally {
                runCatching { spendKey.close() }
                entropy.fill(0)
            }
            createdFile = true
            wallet = w
            w.save()
            seedPhrase = words.joinToString(" ")
            seedWords = words
            verified = false
            invoices = emptyList()
            labels = emptyMap()
            walletName = cleanName
            phase = Phase.NEEDS_BACKUP
            vaultStore.write(newSalt, newKey, currentVaultData())
            persistNode()
            true
        } catch (ce: CancellationException) {
            cleanupFailedCreate()
            throw ce
        } catch (t: Throwable) {
            cleanupFailedCreate(createdFile)
            error = friendlyError(t)
            false
        } finally {
            busy = false
        }
    }

    private fun cleanupFailedCreate(walletCreated: Boolean = false) {
        runCatching { wallet?.close() }
        wallet = null
        walletDataStore = null
        if (walletCreated || !vaultStore.exists()) {
            runCatching { vaultStore.walletFile.delete() }
            runCatching { vaultStore.vaultFile.delete() }
        }
        Crypto.wipe(key)
        key = null
        salt = null
        seedWords = emptyList()
        seedPhrase = ""
        phase = if (vaultStore.exists()) Phase.LOCKED else Phase.SETUP
    }

    suspend fun restoreWallet(
        name: String,
        password: String,
        mnemonic: String,
        restoreHeight: Int?,
        creationDate: String?,
    ): Boolean {
        if (busy) return false
        if (vaultStore.exists()) {
            error = "A wallet already exists on this device"
            return false
        }
        busy = true
        error = null
        val cleanName = name.trim().ifEmpty { "My wallet" }
        val words = mnemonic.trim().lowercase().replace(Regex("\\s+"), " ")
        return try {
            val restorePoint = when {
                restoreHeight != null -> RestorePoint.blockHeight(restoreHeight)
                !creationDate.isNullOrBlank() -> RestorePoint.creationTime(LocalDate.parse(creationDate.trim()))
                else -> RestorePoint.Genesis
            }
            val recovered = runCatching { MoneroMnemonic.recoverEntropy(words) }.getOrNull()
                ?: throw IllegalArgumentException("Invalid 25-word recovery seed")
            val entropy = recovered.entropy
            val spendKey = SecretKey(entropy)
            recovered.close()
            val newSalt = Crypto.randomBytes(Crypto.SALT_SIZE)
            val newKey = withContext(Dispatchers.Default) { Crypto.deriveKey(password.toCharArray(), newSalt) }
            key = newKey
            salt = newSalt
            val store = EncryptedWalletDataStore(
                file = vaultStore.walletFile,
                salt = newSalt,
                keyProvider = { key },
                newFile = true,
            )
            walletDataStore = store
            val w = try {
                getProvider().restoreWallet(
                    network = MoneroNetwork.Mainnet,
                    dataStore = store,
                    client = buildNodeClient(),
                    secretSpendKey = spendKey,
                    restorePoint = restorePoint,
                )
            } finally {
                runCatching { spendKey.close() }
                entropy.fill(0)
            }
            wallet = w
            w.save()
            seedPhrase = words
            verified = true
            invoices = emptyList()
            labels = emptyMap()
            walletName = cleanName
            vaultStore.write(newSalt, newKey, currentVaultData())
            persistNode()
            phase = Phase.READY
            startLoops()
            true
        } catch (ce: CancellationException) {
            cleanupFailedCreate()
            throw ce
        } catch (t: Throwable) {
            cleanupFailedCreate()
            error = friendlyError(t)
            false
        } finally {
            busy = false
        }
    }

    suspend fun completeBackup(): Boolean {
        val w = wallet ?: return false
        verified = true
        seedWords = emptyList()
        persistVault()
        persistNode()
        phase = Phase.READY
        // confirm the freshly created wallet can be saved with the key
        runCatching { w.save() }
        startLoops()
        return true
    }

    suspend fun unlock(password: String): Boolean {
        if (busy) return false
        busy = true
        error = null
        return try {
            // A background sync session may still be alive behind the lock
            // screen; resume it directly instead of reopening the wallet file.
            val activeWallet = wallet
            val activeKey = key
            val activeSalt = salt
            if (activeWallet != null && activeKey != null && activeSalt != null) {
                val ok = withContext(Dispatchers.Default) {
                    vaultStore.verifyPassword(password.toCharArray(), activeSalt, activeKey)
                }
                if (!ok) {
                    error = "Wrong password"
                    return false
                }
                phase = Phase.READY
                appInForeground = true
                stopBackgroundService()
                error = null
                return true
            }
            val loaded = withContext(Dispatchers.Default) { vaultStore.unlock(password.toCharArray()) }
            if (loaded == null) {
                error = "Wrong password"
                return false
            }
            val store = EncryptedWalletDataStore(
                file = vaultStore.walletFile,
                salt = loaded.salt,
                keyProvider = { key },
                newFile = false,
            )
            key = loaded.key
            salt = loaded.salt
            walletDataStore = store
            val w = try {
                getProvider().openWallet(MoneroNetwork.Mainnet, store, buildNodeClient())
            } catch (t: Throwable) {
                Crypto.wipe(key); key = null; salt = null; walletDataStore = null
                error = friendlyError(t)
                return false
            }
            wallet = w
            invoices = loaded.data.invoices.toList()
            labels = loaded.data.labels.toMap()
            verified = loaded.data.verified
            seedPhrase = loaded.data.seed
            if (!verified) {
                seedWords = seedWordsOf(seedPhrase)
                phase = Phase.NEEDS_BACKUP
            } else {
                phase = Phase.READY
                startLoops()
            }
            true
        } catch (t: Throwable) {
            error = friendlyError(t)
            false
        } finally {
            busy = false
        }
    }

    suspend fun finishBackupVerification(verifiedNow: Boolean): Boolean {
        verified = verifiedNow
        seedWords = emptyList()
        persistVault()
        persistNode()
        if (!verifiedNow) return false
        phase = Phase.READY
        startLoops()
        return true
    }

    fun lock() {
        if (!vaultStore.exists()) return
        stopBackgroundService()
        stopLoops()
        runCatching { wallet?.close() }
        wallet = null
        walletDataStore = null
        // Drop the sandboxed service binding too, so the next unlock starts from
        // a clean wallet engine (and a crashed engine is rebound automatically).
        runCatching { provider?.disconnect() }
        runCatching { provider?.close() }
        provider = null
        ledger = null
        seedWords = emptyList()
        seedPhrase = ""
        chainHeight = 0
        nodeTargetHeight = 0
        nodeReachable = null
        refreshing = false
        refreshError = null
        error = null
        notice = null
        Crypto.wipe(key)
        key = null
        salt = null
        phase = Phase.LOCKED
    }

    suspend fun checkPassword(password: String): Boolean {
        val k = key ?: return false
        val s = salt ?: return false
        return withContext(Dispatchers.Default) {
            vaultStore.verifyPassword(password.toCharArray(), s, k)
        }
    }

    suspend fun revealSeed(password: String): List<String>? {
        if (!checkPassword(password)) {
            error = "Wrong password"
            return null
        }
        val words = seedWordsOf(seedPhrase)
        if (words.size < 25) {
            // Very old vault without a stored seed: recovery comes from the
            // encrypted vault backup, never from a blank display.
            error = "The recovery seed for this wallet is not stored on this device. Use your written backup."
            return null
        }
        return words
    }

    fun dismissSeed() {
        if (phase == Phase.READY) seedWords = emptyList()
    }

    // ------------------------------------------------------------- subaddresses

    fun subaddresses(): List<AccountAddress> {
        val current = ledger ?: return emptyList()
        return current.indexedAccounts.flatMap { it.addresses }
    }

    fun labelFor(address: AccountAddress): String {
        val base = address.publicAddress.address
        labels[base]?.let { if (it.isNotBlank()) return it }
        return if (address.isPrimaryAddress) "Primary account" else "Subaddress #${address.subAddressIndex}"
    }

    suspend fun createSubaddress(label: String): AccountAddress? {
        val w = wallet ?: return null
        return try {
            val created = w.createSubAddressForAccount(0)
            if (label.isNotBlank()) {
                labels = labels + (created.publicAddress.address to label.trim().take(60))
                persistVault()
            }
            created
        } catch (t: Throwable) {
            error = friendlyError(t)
            null
        }
    }

    // ---------------------------------------------------------------- invoicing

    suspend fun createInvoice(amountText: String, note: String): Invoice? {
        val atomic = parseXmrToAtomic(amountText) ?: run {
            error = "Enter a valid amount in XMR (up to 12 decimals)"
            return null
        }
        if (atomic <= 0) {
            error = "Invoice amount must be greater than zero"
            return null
        }
        val id = Crypto.randomBytes(3).joinToString("") { "%02x".format(it) }
        val created = createSubaddress("invoice-$id") ?: return null
        val invoice = Invoice(
            id = id,
            address = created.publicAddress.address,
            addressIndex = created.subAddressIndex,
            amountAtomic = atomic,
            note = note.trim().take(120),
            createdAt = System.currentTimeMillis(),
        )
        invoices = listOf(invoice) + invoices
        persistVault()
        return invoice
    }

    fun markInvoicePaid(id: String) {
        invoices = invoices.map { invoice ->
            if (invoice.id == id && invoice.status != "paid") {
                invoice.copy(
                    status = "paid",
                    paidAmountAtomic = invoice.amountAtomic,
                    paidTxId = "manual",
                    paidAt = System.currentTimeMillis(),
                )
            } else {
                invoice
            }
        }
        persistVault()
    }

    fun toggleInvoiceCancelled(id: String) {
        invoices = invoices.map { invoice ->
            if (invoice.id != id) return@map invoice
            if (invoice.status == "open") {
                invoice.copy(status = "cancelled")
            } else {
                invoice.copy(status = "open", paidAmountAtomic = 0, paidTxId = "", paidAt = 0)
            }
        }
        persistVault()
    }

    fun deleteInvoice(id: String) {
        invoices = invoices.filterNot { it.id == id }
        persistVault()
    }

    // -------------------------------------------------------------------- send

    suspend fun createPendingPayment(addressInput: String, amountText: String, priority: FeePriority): PendingTransfer? {
        val w = wallet ?: return null
        val parsed = parsePaymentInput(addressInput)
        val amountTextFinal = amountText.ifBlank { parsed.amountAtomic?.let { formatXmr(it) } ?: "" }
        val atomic = parseXmrToAtomic(amountTextFinal) ?: run {
            error = "Enter a valid amount in XMR"
            return null
        }
        if (atomic <= 0) {
            error = "Amount must be greater than zero"
            return null
        }
        validateMainnetAddress(parsed.address)?.let {
            error = it
            return null
        }
        return try {
            val recipient = PublicAddress.parse(parsed.address.trim())
            val request = PaymentRequest(
                paymentDetails = listOf(PaymentDetail(MoneroAmount(atomic), recipient)),
                spendingAccountIndex = 0,
                feePriority = priority,
            )
            w.createTransfer(request)
        } catch (t: Throwable) {
            error = friendlyError(t)
            null
        }
    }

    suspend fun commitPendingTransfer(pending: PendingTransfer): Boolean {
        return try {
            val ok = pending.commit()
            refreshRequests.trySend(Unit)
            ok
        } catch (t: Throwable) {
            error = friendlyError(t)
            false
        } finally {
            runCatching { pending.close() }
        }
    }

    // -------------------------------------------------------------- node / tor

    fun refreshNow() {
        refreshRequests.trySend(Unit)
    }

    fun clearError() {
        error = null
    }

    fun clearNotice() {
        notice = null
    }

    fun rememberSwapOrder(id: String?) {
        swapOrderId = id.orEmpty()
        prefs.edit().putString("swap_order_id", swapOrderId).apply()
    }

    // ------------------------------------------------------- background sync

    fun updateBackgroundSync(enabled: Boolean) {
        backgroundSync = enabled
        prefs.edit().putBoolean("background_sync", enabled).apply()
        if (!enabled) stopBackgroundService()
    }

    /** Returns true the first time, so the notification permission is asked once. */
    fun claimNotificationPrompt(): Boolean {
        if (prefs.getBoolean("notif_prompted", false)) return false
        prefs.edit().putBoolean("notif_prompted", true).apply()
        return true
    }

    private fun backgroundSyncNeeded(): Boolean {
        if (!backgroundSync) return false
        if (wallet == null || key == null || salt == null) return false
        if (nodeReachable == false) return false
        val current = ledger ?: return true
        return syncStatus(current).percent < 0.999f || refreshing
    }

    private fun startBackgroundService() {
        if (backgroundSyncing) return
        backgroundSyncing = true
        runCatching { BackgroundSyncService.start(appContext) }
    }

    private fun stopBackgroundService() {
        if (!backgroundSyncing) return
        backgroundSyncing = false
        runCatching { BackgroundSyncService.stop(appContext) }
    }

    fun onAppForeground() {
        appInForeground = true
        stopBackgroundService()
    }

    fun onAppPaused() {
        val sessionAlive = wallet != null && key != null
        if ((phase == Phase.READY || (phase == Phase.LOCKED && sessionAlive)) && backgroundSyncNeeded()) {
            startBackgroundService()
        }
    }

    @Suppress("UNUSED_PARAMETER")
    fun onAppStopped() {
        appInForeground = false
        val sessionAlive = wallet != null && key != null
        when {
            phase == Phase.READY -> {
                if (backgroundSyncNeeded()) {
                    // Lock the UI but keep the wallet session alive so the
                    // foreground sync service can finish scanning.
                    phase = Phase.LOCKED
                    error = null
                    notice = null
                    startBackgroundService()
                } else {
                    stopBackgroundService()
                    lock()
                }
            }
            phase == Phase.LOCKED && sessionAlive -> {
                if (backgroundSyncNeeded()) {
                    startBackgroundService()
                } else {
                    stopBackgroundService()
                    lock()
                }
            }
            else -> stopBackgroundService()
        }
    }

    private fun finishBackgroundSyncIfDone() {
        if (phase != Phase.LOCKED || appInForeground) return
        val current = ledger ?: return
        if (syncStatus(current).percent >= 0.999f && !refreshing) {
            stopBackgroundService()
            // Sync complete: save/drop keys; next unlock opens the saved wallet.
            lock()
        }
    }

    fun setThemeDark(dark: Boolean) {
        darkTheme = dark
        prefs.edit().putBoolean("theme_dark", dark).apply()
    }

    private fun reattachNetworkClient() {
        try {
            wallet?.moneroNodeClient?.httpClient = buildHttpClient()
        } catch (_: Throwable) {
        }
    }

    suspend fun setNode(newNode: Node) {
        // Save scanned blocks first so a switch never loses progress.
        if (wallet != null) saveWalletQuietly()
        node = newNode
        nodeFlow.value = listOf(newNode.toRemoteNode())
        nodeReachable = null
        chainHeight = 0
        nodeTargetHeight = 0
        refreshError = null
        persistNode()
        reattachNetworkClient()
        refreshRequests.trySend(Unit)
        pollNodeInfo()
    }

    suspend fun setUseTor(enabled: Boolean) {
        if (wallet != null) saveWalletQuietly()
        useTor = enabled
        persistNode()
        reattachNetworkClient()
        if (enabled) probeOrbot()
        refreshRequests.trySend(Unit)
        pollNodeInfo()
    }

    suspend fun probeOrbot(): Boolean {
        val ok = withContext(Dispatchers.IO) {
            try {
                Socket().use { socket ->
                    socket.connect(SocketAddress("127.0.0.1", 9050), 1200)
                }
                true
            } catch (_: Throwable) {
                false
            }
        }
        torAvailable = ok
        return ok
    }

    suspend fun testNode(candidate: Node, tor: Boolean = useTor): NodeTestResult {
        if (tor) {
            val orb = withContext(Dispatchers.IO) {
                try {
                    Socket().use { it.connect(SocketAddress("127.0.0.1", 9050), 1200) }
                    true
                } catch (_: Throwable) {
                    false
                }
            }
            torAvailable = orb
            if (!orb) {
                return NodeTestResult(false, message = "Orbot SOCKS proxy not found on 127.0.0.1:9050. Start Orbot and enable its SOCKS proxy.")
            }
        }
        val client = buildHttpClient(tor).newBuilder()
            .callTimeout(12, TimeUnit.SECONDS)
            .build()
        val started = System.currentTimeMillis()
        return try {
            val result = withContext(Dispatchers.IO) {
                val body = """{"jsonrpc":"2.0","id":"0","method":"get_info"}"""
                    .toRequestBody("application/json".toMediaType())
                val request = Request.Builder().url("${candidate.url}/json_rpc").post(body).build()
                client.newCall(request).execute().use { response ->
                    if (!response.isSuccessful) throw IOException("HTTP ${response.code}")
                    val text = response.body?.string().orEmpty()
                    val json = JSONObject(text)
                    val info = json.optJSONObject("result") ?: json
                    info.optInt("height", 0)
                }
            }
            NodeTestResult(
                success = true,
                height = result,
                latencyMs = System.currentTimeMillis() - started,
                message = "Connected — chain height ${"%,d".format(result)}",
            )
        } catch (t: Throwable) {
            NodeTestResult(false, message = t.message ?: "Connection failed")
        } finally {
            client.dispatcher.executorService.shutdown()
            client.connectionPool.evictAll()
        }
    }

    private suspend fun pollNodeInfo() {
        val candidate = node
        val tor = useTor
        if (tor && torAvailable == null) {
            probeOrbot()
        }
        try {
            val info = withContext(Dispatchers.IO) {
                val client = buildHttpClient(tor).newBuilder()
                    .callTimeout(8, TimeUnit.SECONDS)
                    .connectTimeout(4, TimeUnit.SECONDS)
                    .readTimeout(6, TimeUnit.SECONDS)
                    .build()
                try {
                    val body = """{"jsonrpc":"2.0","id":"0","method":"get_info"}"""
                        .toRequestBody("application/json".toMediaType())
                    val request = Request.Builder().url("${candidate.url}/json_rpc").post(body).build()
                    client.newCall(request).execute().use { response ->
                        if (!response.isSuccessful) throw IOException("HTTP ${response.code}")
                        val json = JSONObject(response.body?.string().orEmpty())
                        val result = json.optJSONObject("result") ?: json
                        Pair(result.optInt("height", 0), result.optInt("target_height", 0))
                    }
                } finally {
                    client.dispatcher.executorService.shutdown()
                    client.connectionPool.evictAll()
                }
            }
            if (candidate == node) {
                chainHeight = info.first
                nodeTargetHeight = info.second
                nodeReachable = true
            }
        } catch (ce: CancellationException) {
            throw ce
        } catch (_: Throwable) {
            if (candidate == node) {
                nodeReachable = false
            }
        }
    }

    fun syncStatus(currentLedger: Ledger?): SyncStatus {
        val reachable = nodeReachable
        if (reachable == false && currentLedger != null) {
            return SyncStatus(0f, "Node unreachable — showing cached data", false)
        }
        if (currentLedger == null) {
            return SyncStatus(0f, if (reachable == false) "Node unreachable" else "Opening wallet…", reachable)
        }
        val walletHeight = currentLedger.checkedAt.height
        val networkHeight = maxOf(chainHeight, nodeTargetHeight)
        if (networkHeight <= 0) {
            return SyncStatus(0f, "Wallet block ${"%,d".format(walletHeight)}", reachable)
        }
        return if (walletHeight >= networkHeight - 1) {
            SyncStatus(1f, "Synced to block ${"%,d".format(walletHeight)} (100%)", true)
        } else {
            val fraction = (walletHeight.toFloat() / networkHeight.toFloat()).coerceIn(0f, 1f)
            val percent = (fraction * 100f).coerceAtMost(99.9f)
            SyncStatus(
                fraction,
                "Syncing wallet — ${"%,d".format(walletHeight)} of ${"%,d".format(networkHeight)} blocks (${"%.1f".format(percent)}%)",
                true,
            )
        }
    }


}

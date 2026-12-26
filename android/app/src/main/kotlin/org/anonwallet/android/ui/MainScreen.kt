package org.anonwallet.android.ui

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Send
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import im.molly.monero.sdk.AccountAddress
import im.molly.monero.sdk.Ledger
import im.molly.monero.sdk.TxState
import im.molly.monero.sdk.Transaction
import kotlinx.coroutines.launch
import org.anonwallet.android.BuildConfig
import org.anonwallet.android.core.DefaultNodes
import org.anonwallet.android.core.Invoice
import org.anonwallet.android.core.WalletController
import org.anonwallet.android.core.buildMoneroUri
import org.anonwallet.android.core.formatInstant
import org.anonwallet.android.core.formatTimestamp
import org.anonwallet.android.core.formatXmr
import org.anonwallet.android.core.formatXmrShort
import org.anonwallet.android.core.shortAddress
import java.time.Instant

private data class TabItem(val id: String, val label: String, val icon: ImageVector)

private val TABS = listOf(
    TabItem("home", "Home", Icons.Filled.Home),
    TabItem("receive", "Receive", Icons.Filled.AccountCircle),
    TabItem("send", "Send", Icons.Filled.Send),
    TabItem("history", "History", Icons.Filled.List),
    TabItem("more", "More", Icons.Filled.MoreVert),
)

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

private fun ensureNotificationPermission(context: Context, controller: WalletController, askOnce: Boolean = false) {
    if (Build.VERSION.SDK_INT < 33) return
    if (ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) return
    if (askOnce && !controller.claimNotificationPrompt()) return
    val activity = context.findActivity() ?: return
    runCatching {
        ActivityCompat.requestPermissions(activity, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1001)
    }
}

@Composable
fun MainScreen(controller: WalletController) {
    var tab by rememberSaveable { mutableStateOf("home") }
    var overlay by rememberSaveable { mutableStateOf<String?>(null) }
    val permissionContext = LocalContext.current
    LaunchedEffect(Unit) {
        if (controller.backgroundSync) {
            ensureNotificationPermission(permissionContext, controller, askOnce = true)
        }
    }

    if (overlay == "invoices") {
        InvoiceScreen(controller, onBack = { overlay = null })
        return
    }
    if (overlay == "swap") {
        SwapScreen(controller, onBack = { overlay = null })
        return
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        bottomBar = {
            BottomBar(current = tab, onSelect = { tab = it })
        },
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
        ) {
            NoticeBanner(
                message = controller.notice,
                onDismiss = { controller.clearNotice() },
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 4.dp),
            )
            when (tab) {
                "receive" -> ReceiveTab(controller)
                "send" -> SendTab(controller)
                "history" -> HistoryTab(controller)
                "more" -> MoreTab(controller, onInvoices = { overlay = "invoices" }, onSwap = { overlay = "swap" })
                else -> HomeTab(
                    controller,
                    onInvoices = { overlay = "invoices" },
                    onSwap = { overlay = "swap" },
                    onNavigate = { tab = it },
                )
            }
        }
    }
}

@Composable
private fun BottomBar(current: String, onSelect: (String) -> Unit) {
    // Custom bar: five equal cells, compact labels sized in dp so long labels
    // like "Receive" never clip at large system font scales.
    val density = LocalDensity.current
    val labelSize = with(density) { 11.dp.toSp() }
    Surface(color = MaterialTheme.colorScheme.surface, shadowElevation = 8.dp) {
        Column {
            HorizontalDivider(color = MaterialTheme.colorScheme.outline)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(60.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                TABS.forEach { item ->
                    val selected = current == item.id
                    val tint = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxHeight()
                            .clickable { onSelect(item.id) },
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.Center,
                    ) {
                        Icon(item.icon, contentDescription = item.label, tint = tint, modifier = Modifier.size(22.dp))
                        Spacer(Modifier.height(2.dp))
                        Text(
                            text = item.label,
                            fontSize = labelSize,
                            lineHeight = labelSize,
                            maxLines = 1,
                            softWrap = false,
                            color = tint,
                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ScreenScroll(content: @Composable () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) { content() }
}

@Composable
private fun Header(title: String, subtitle: String? = null, action: @Composable () -> Unit = {}) {
    Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleLarge)
            if (!subtitle.isNullOrBlank()) DimText(subtitle)
        }
        action()
    }
}

// ------------------------------------------------------------------- Home tab

@Composable
private fun HomeTab(controller: WalletController, onInvoices: () -> Unit, onSwap: () -> Unit, onNavigate: (String) -> Unit) {
    val context = LocalContext.current
    val ledger = controller.ledger
    val balance = ledger?.getBalance()
    val chain = ledger?.checkedAt?.height
    val sync = controller.syncStatus(ledger)
    val total = balance?.totalAmount?.atomicUnits ?: 0L
    val available = if (ledger != null && balance != null) balance.unlockedAmountAt(ledger.checkedAt).atomicUnits else 0L
    val pending = balance?.pendingAmount?.atomicUnits ?: 0L

    ScreenScroll {
        Header(
            title = "AnonWallet",
            subtitle = controller.walletName.ifBlank { "Monero wallet" },
            action = {
                TextButton(onClick = { controller.setThemeDark(!controller.darkTheme) }) {
                    Text(if (controller.darkTheme) "Light" else "Dark")
                }
            },
        )

        AnonCard {
            Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                DimText("Total balance")
                Text(
                    text = "${formatXmrShort(total)} XMR",
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                    fontSize = 32.sp,
                    color = MaterialTheme.colorScheme.primary,
                )
                val parts = mutableListOf("Available ${formatXmrShort(available)} XMR")
                if (pending > 0) parts.add("Pending ${formatXmrShort(pending)} XMR")
                DimText(parts.joinToString(" · "))
                Spacer(Modifier.height(6.dp))
                androidx.compose.material3.LinearProgressIndicator(
                    progress = { sync.percent },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(7.dp),
                    color = MaterialTheme.colorScheme.primary,
                    trackColor = MaterialTheme.colorScheme.surfaceVariant,
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    DimText(
                        text = sync.label,
                        modifier = Modifier.weight(1f),
                    )
                    TextButton(
                        onClick = { controller.refreshNow() },
                        enabled = !controller.refreshing,
                    ) { Text(if (controller.refreshing) "Syncing…" else "Refresh") }
                }
                val refreshError = controller.refreshError
                if (refreshError != null) {
                    DimText("Sync issue: $refreshError", color = AnonColors.Amber)
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Checkbox(
                        checked = controller.backgroundSync,
                        onCheckedChange = { checked ->
                            controller.updateBackgroundSync(checked)
                            if (checked) ensureNotificationPermission(context, controller)
                        },
                    )
                    Text(
                        text = "Sync in background (or if the phone locks)",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier
                            .weight(1f)
                            .clickable {
                                val next = !controller.backgroundSync
                                controller.updateBackgroundSync(next)
                                if (next) ensureNotificationPermission(context, controller)
                            },
                    )
                }
            }
        }

        ErrorBanner(controller.error, onDismiss = { controller.clearError() })

        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SecondaryButton("Receive", { onNavigate("receive") }, Modifier.weight(1f))
                SecondaryButton("Send", { onNavigate("send") }, Modifier.weight(1f))
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SecondaryButton("Swap", onSwap, Modifier.weight(1f))
                SecondaryButton("Invoicing", onInvoices, Modifier.weight(1f))
            }
        }

        AnonCard {
            Row(
                modifier = Modifier.padding(14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    CardTitle("Node")
                    DimText(controller.node.address)
                    DimText(
                        when {
                            controller.nodeReachable == true -> "Connected"
                            controller.nodeReachable == false -> "Unreachable — showing cached data"
                            else -> "Connecting…"
                        },
                        color = if (controller.nodeReachable == true) AnonColors.Green else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Column(horizontalAlignment = Alignment.End) {
                    DimText(if (controller.useTor) "Tor on" else "Tor off")
                    if (controller.useTor) {
                        DimText(
                            when (controller.torAvailable) {
                                true -> "Orbot reachable"
                                false -> "Orbot offline"
                                else -> "Checking Orbot…"
                            },
                        )
                    }
                }
            }
        }

        val recent = ledger?.transactions
            ?.sortedByDescending { it.blockTimestamp ?: Instant.MAX }
            ?.take(4)
            .orEmpty()
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Recent activity", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
            if (ledger != null) TextButton(onClick = { onNavigate("history") }) { Text("See all") }
        }
        if (ledger == null) {
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(8.dp)) {
                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(10.dp))
                DimText("Opening wallet…")
            }
        } else if (recent.isEmpty()) {
            AnonCard { EmptyState("No transactions yet. Receive XMR with a fresh address or an invoice.") }
        } else {
            recent.forEach { tx ->
                TransactionRow(tx, ledger.checkedAt.height)
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

// ---------------------------------------------------------------- Receive tab

@Composable
private fun ReceiveTab(controller: WalletController) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val addresses = controller.subaddresses()
    var selected by remember { mutableStateOf<String?>(null) }
    var menuOpen by remember { mutableStateOf(false) }
    var newLabel by remember { mutableStateOf("") }
    var creating by remember { mutableStateOf(false) }

    val current: AccountAddress? = addresses.firstOrNull { it.publicAddress.address == selected }
        ?: addresses.firstOrNull { it.isPrimaryAddress }
        ?: addresses.firstOrNull()
    LaunchedEffect(addresses) {
        if (selected == null || addresses.none { it.publicAddress.address == selected }) {
            val fallback = addresses.firstOrNull { it.isPrimaryAddress } ?: addresses.firstOrNull()
            selected = fallback?.publicAddress?.address
        }
    }

    ScreenScroll {
        Header("Receive Monero", "Your addresses stay on this device. Share one to receive XMR.")
        ErrorBanner(controller.error, onDismiss = { controller.clearError() })
        val address = current?.publicAddress?.address
        if (address == null) {
            AnonCard {
                Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    Spacer(Modifier.width(10.dp))
                    DimText("Preparing addresses…")
                }
            }
            return@ScreenScroll
        }

        Box(Modifier.fillMaxWidth()) {
            SecondaryButton(
                text = controller.labelFor(current) + "  ▾",
                onClick = { menuOpen = true },
                modifier = Modifier.fillMaxWidth(),
            )
            DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                addresses.forEach { addr ->
                    DropdownMenuItem(
                        text = {
                            Column {
                                Text(controller.labelFor(addr))
                                DimText(shortAddress(addr.publicAddress.address, 14, 10))
                            }
                        },
                        onClick = {
                            selected = addr.publicAddress.address
                            menuOpen = false
                        },
                    )
                }
            }
        }

        AnonCard {
            Column(
                modifier = Modifier.fillMaxWidth().padding(16.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                QrCode(data = address, size = 230.dp)
                MonoText(address, fontSize = 12)
                PrimaryButton(
                    text = "Copy address",
                    onClick = { copyToClipboard(context, address, "Address copied") },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                CardTitle("New subaddress")
                DimText("Create a labelled subaddress to keep payments separate on-chain.")
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    LabeledField(
                        value = newLabel,
                        onValueChange = { newLabel = it.take(40) },
                        label = "Label",
                        modifier = Modifier.weight(1f),
                        enabled = !creating,
                    )
                    SecondaryButton(
                        text = if (creating) "Creating…" else "Create",
                        onClick = {
                            if (creating) return@SecondaryButton
                            creating = true
                            controller.error = null
                            scope.launch {
                                val created = controller.createSubaddress(newLabel.ifBlank { "Subaddress" })
                                creating = false
                                if (created != null) {
                                    newLabel = ""
                                    selected = created.publicAddress.address
                                }
                            }
                        },
                        enabled = !creating,
                    )
                }
            }
        }
        DimText("Always verify an address before sharing it. Subaddresses belong to this wallet and keep payers separate on-chain.")
        Spacer(Modifier.height(8.dp))
    }
}

// ---------------------------------------------------------------- History tab

@Composable
private fun HistoryTab(controller: WalletController) {
    val ledger = controller.ledger
    val transactions = ledger?.transactions
        ?.sortedByDescending { it.blockTimestamp ?: Instant.MAX }
        .orEmpty()

    ScreenScroll {
        Header("History", "Incoming and outgoing wallet transactions")
        ErrorBanner(controller.error, onDismiss = { controller.clearError() })
        if (ledger == null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(10.dp))
                DimText("Loading transactions…")
            }
        } else if (transactions.isEmpty()) {
            AnonCard { EmptyState("No transactions yet. New activity will show up here after syncing.") }
        } else {
            transactions.forEach { tx ->
                TransactionRow(tx, ledger.checkedAt.height)
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

@Composable
private fun TransactionRow(tx: Transaction, chainHeight: Int) {
    var expanded by remember { mutableStateOf(false) }
    val context = LocalContext.current
    val atomic = tx.amount.atomicUnits
    val received = atomic > 0
    val state = tx.state
    val onChain = state is TxState.OnChain
    val stateLabel = when (state) {
        is TxState.OnChain -> "Confirmed"
        TxState.InMemoryPool -> "In mempool"
        TxState.BeingProcessed -> "Pending"
        TxState.Failed -> "Failed"
        TxState.OffChain -> "Off-chain"
    }
    val accent = when {
        !onChain -> AnonColors.Amber
        received -> AnonColors.Green
        else -> AnonColors.Danger
    }
    AnonCard {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(
                        text = (if (received) "+" else "") + formatXmrShort(atomic) + " XMR",
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.Bold,
                        fontSize = 16.sp,
                        color = accent,
                    )
                    DimText(
                        (if (received) "Received" else "Sent") + " · " + stateLabel +
                            " · " + formatInstant(tx.blockTimestamp),
                    )
                }
                TextButton(onClick = { expanded = !expanded }) { Text(if (expanded) "Less" else "Details") }
            }
            if (expanded) {
                Spacer(Modifier.height(4.dp))
                MonoText("TXID  ${tx.txId}", fontSize = 11, selectable = true)
                DimText("Fee: ${formatXmr(tx.fee.atomicUnits)} XMR")
                val blockHeight = tx.blockHeight
                if (blockHeight != null) {
                    val confirmations = (chainHeight - blockHeight).coerceAtLeast(0)
                    DimText("Block: ${"%,d".format(blockHeight)} · $confirmations confirmations")
                }
                if (tx.payments.isNotEmpty()) {
                    val recipient = tx.payments.first().recipientAddress.address
                    MonoText("To  $recipient", fontSize = 11)
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    SecondaryButton("Copy TXID", { copyToClipboard(context, tx.txId, "Transaction ID copied") })
                }
            }
        }
    }
}

// ------------------------------------------------------------------- More tab

@Composable
private fun MoreTab(controller: WalletController, onInvoices: () -> Unit, onSwap: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var showNodeDialog by remember { mutableStateOf(false) }
    var askSeedPassword by remember { mutableStateOf(false) }
    var seedWords by remember { mutableStateOf<List<String>?>(null) }
    var torChecking by remember { mutableStateOf(false) }

    ScreenScroll {
        Header("More", "Invoices, node, security and appearance")

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        CardTitle("Invoicing")
                        DimText("Request a specific amount on a fresh subaddress; marked paid automatically.")
                    }
                    Spacer(Modifier.width(8.dp))
                    SecondaryButton("Open", onInvoices)
                }
                HorizontalDivider(color = MaterialTheme.colorScheme.outline)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        CardTitle("Swap")
                        DimText("Non-custodial XMR swaps via AnonRoute. Tor is used when enabled.")
                    }
                    Spacer(Modifier.width(8.dp))
                    SecondaryButton("Open", onSwap)
                }
            }
        }

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                CardTitle("Node & Tor")
                DimText("Current node: ${controller.node.name}")
                MonoText(controller.node.address, fontSize = 12)
                DimText(
                    when {
                        controller.nodeReachable == true -> "Node reachable · chain height ${"%,d".format(maxOf(controller.chainHeight, controller.nodeTargetHeight))}"
                        controller.nodeReachable == false -> "Node unreachable — check the node or switch to another"
                        else -> "Checking node…"
                    },
                )
                Text("Route through Tor (Orbot)", style = MaterialTheme.typography.bodyMedium)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Switch(
                        checked = controller.useTor,
                        onCheckedChange = { checked ->
                            scope.launch { controller.setUseTor(checked) }
                        },
                    )
                    Spacer(Modifier.width(10.dp))
                    DimText(
                        text = if (controller.useTor) {
                            "Traffic uses Orbot's SOCKS proxy on 127.0.0.1:9050. Onion nodes require Tor."
                        } else {
                            "Off by default: connects directly to the node, which can see your IP address."
                        },
                        modifier = Modifier.weight(1f),
                    )
                }
                if (controller.useTor) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        DimText(
                            when (controller.torAvailable) {
                                true -> "Orbot SOCKS proxy found on 127.0.0.1:9050"
                                false -> "Orbot SOCKS proxy not found — start Orbot first"
                                else -> "Not checked yet"
                            },
                            color = when (controller.torAvailable) {
                                true -> AnonColors.Green
                                false -> AnonColors.Danger
                                else -> MaterialTheme.colorScheme.onSurfaceVariant
                            },
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(
                            enabled = !torChecking,
                            onClick = {
                                torChecking = true
                                scope.launch {
                                    controller.probeOrbot()
                                    torChecking = false
                                }
                            },
                        ) { Text("Check Orbot") }
                    }
                }
                SecondaryButton("Change node…", { showNodeDialog = true }, Modifier.fillMaxWidth())
            }
        }

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                CardTitle("Background sync")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Sync in background (or if the phone locks)", style = MaterialTheme.typography.bodyMedium)
                        DimText(
                            "Keeps syncing while AnonWallet is in the background or the phone is locked. " +
                                "A notification stays visible while it runs. The app stays locked behind your password; " +
                                "the wallet session is closed as soon as the sync finishes.",
                        )
                    }
                    Spacer(Modifier.width(10.dp))
                    Switch(
                        checked = controller.backgroundSync,
                        onCheckedChange = { checked ->
                            controller.updateBackgroundSync(checked)
                            if (checked) ensureNotificationPermission(context, controller)
                        },
                    )
                }
            }
        }

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                CardTitle("Security")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Dark theme", style = MaterialTheme.typography.bodyMedium)
                        DimText(if (controller.darkTheme) "Security-console dark palette" else "Light palette")
                    }
                    Switch(
                        checked = controller.darkTheme,
                        onCheckedChange = { controller.setThemeDark(it) },
                    )
                }
                DimText("• The wallet UI locks automatically when AnonWallet leaves the foreground.")
                DimText("• Screenshots and recent-app previews are blocked.")
                DimText("• Sending XMR and revealing the seed ask for your password again.")
                SecondaryButton("Show recovery seed", { askSeedPassword = true }, Modifier.fillMaxWidth())
                SecondaryButton("Lock wallet now", { controller.lock() }, Modifier.fillMaxWidth())
            }
        }

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                CardTitle("About")
                DimText("AnonWallet for Android ${BuildConfig.VERSION_NAME}")
                DimText("Self-custodial Monero wallet. Keys are generated and stored only on this device. Powered by the open-source Molly Monero Wallet SDK (GPL-3.0).")
                DimText("No software wallet is unhackable. Keep your seed offline and use a strong password.")
            }
        }
        Spacer(Modifier.height(8.dp))
    }

    if (showNodeDialog) {
        NodeDialog(controller, onDismiss = { showNodeDialog = false })
    }

    if (askSeedPassword) {
        PasswordConfirmDialog(
            title = "Show recovery seed",
            message = "Enter your password to reveal the 25-word seed. Make sure nobody is watching your screen.",
            confirmLabel = "Reveal",
            verify = { password -> controller.checkPassword(password) },
            onVerified = { password ->
                askSeedPassword = false
                scope.launch {
                    val words = controller.revealSeed(password)
                    if (words != null) seedWords = words
                }
            },
            onDismiss = { askSeedPassword = false },
        )
    }

    val shownSeed = seedWords
    if (shownSeed != null) {
        AlertDialog(
            onDismissRequest = {
                seedWords = null
                controller.dismissSeed()
            },
            shape = RoundedCornerShape(22.dp),
            title = { Text("Recovery seed", style = MaterialTheme.typography.titleLarge) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    DimText("Never share these words. Anyone who has them can take your XMR.")
                    for (row in (0 until 25).chunked(3)) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Start) {
                            for (index in row) {
                                Text(
                                    text = "%2d. %s".format(index + 1, shownSeed.getOrElse(index) { "" }),
                                    fontFamily = FontFamily.Monospace,
                                    fontSize = 12.sp,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                            repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                        }
                    }
                }
            },
            confirmButton = {
                Button(onClick = {
                    seedWords = null
                    controller.dismissSeed()
                }) { Text("Hide & clear") }
            },
        )
    }
}

// ------------------------------------------------------------ Invoicing screen

@Composable
fun InvoiceScreen(controller: WalletController, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var amount by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    var creating by remember { mutableStateOf(false) }
    var selectedId by remember { mutableStateOf<String?>(null) }
    var deleteTarget by remember { mutableStateOf<Invoice?>(null) }

    val invoices = controller.invoices
    val selected = invoices.firstOrNull { it.id == selectedId }

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxSize()) {
            TopBar(title = "Invoicing", subtitle = "Payment requests on fresh subaddresses", onBack = onBack)
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp, vertical = 4.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                ErrorBanner(controller.error, onDismiss = { controller.clearError() })
                AnonCard {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        CardTitle("New invoice")
                        LabeledField(
                            value = amount,
                            onValueChange = { amount = it.filter { ch -> ch.isDigit() || ch == '.' }.take(16) },
                            label = "Amount (XMR)",
                            placeholder = "0.000000000000",
                            enabled = !creating,
                        )
                        LabeledField(
                            value = note,
                            onValueChange = { note = it.take(120) },
                            label = "Description / payer (optional)",
                            enabled = !creating,
                        )
                        PrimaryButton(
                            text = "Create invoice",
                            onClick = {
                                if (creating) return@PrimaryButton
                                creating = true
                                controller.error = null
                                scope.launch {
                                    val created = controller.createInvoice(amount, note)
                                    creating = false
                                    if (created != null) {
                                        amount = ""
                                        note = ""
                                        selectedId = created.id
                                    }
                                }
                            },
                            enabled = amount.isNotBlank() && !creating,
                            loading = creating,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        DimText("Each invoice gets its own fresh subaddress so payments are isolated and matched automatically.")
                    }
                }

                if (selected != null) {
                    InvoiceDetailCard(
                        controller = controller,
                        invoice = selected,
                        onCopy = { text, label -> copyToClipboard(context, text, label) },
                        onDelete = { deleteTarget = selected },
                    )
                }

                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Saved invoices", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                    Text("${invoices.size}", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (invoices.isEmpty()) {
                    AnonCard { EmptyState("No invoices yet. Create one above and share its link or QR code.") }
                } else {
                    invoices.forEach { invoice ->
                        InvoiceListRow(
                            invoice = invoice,
                            onView = { selectedId = invoice.id },
                            onDelete = { deleteTarget = invoice },
                        )
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
        }
    }

    val target = deleteTarget
    if (target != null) {
        AlertDialog(
            onDismissRequest = { deleteTarget = null },
            shape = RoundedCornerShape(22.dp),
            title = { Text("Delete invoice?") },
            text = {
                DimText("Delete invoice ${target.id} (${formatXmr(target.amountAtomic)} XMR)? The subaddress stays in your wallet.")
            },
            confirmButton = {
                Button(onClick = {
                    controller.deleteInvoice(target.id)
                    if (selectedId == target.id) selectedId = null
                    deleteTarget = null
                }) { Text("Delete") }
            },
            dismissButton = { TextButton(onClick = { deleteTarget = null }) { Text("Cancel") } },
        )
    }
}

private fun statusLabel(status: String): String = when (status) {
    "paid" -> "Paid"
    "cancelled" -> "Cancelled"
    else -> "Open"
}

@Composable
private fun statusColor(status: String): Color = when (status) {
    "paid" -> AnonColors.Green
    "cancelled" -> AnonColors.Amber
    else -> MaterialTheme.colorScheme.primary
}

@Composable
private fun InvoiceDetailCard(
    controller: WalletController,
    invoice: Invoice,
    onCopy: (String, String) -> Unit,
    onDelete: () -> Unit,
) {
    val link = buildMoneroUri(invoice.address, invoice.amountAtomic, invoice.note)
    AnonCard {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "Invoice ${invoice.id}",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.weight(1f),
                )
                SmallPill(statusLabel(invoice.status), statusColor(invoice.status))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    InvoiceRow("Amount", "${formatXmr(invoice.amountAtomic)} XMR")
                    if (invoice.note.isNotBlank()) InvoiceRow("Description", invoice.note)
                    InvoiceRow("Created", formatTimestamp(invoice.createdAt))
                    InvoiceRow("Subaddress", "#${invoice.addressIndex}")
                    if (invoice.status == "paid") {
                        InvoiceRow("Paid amount", "${formatXmr(if (invoice.paidAmountAtomic > 0) invoice.paidAmountAtomic else invoice.amountAtomic)} XMR")
                        if (invoice.paidTxId.isNotBlank()) InvoiceRow("Transaction", if (invoice.paidTxId == "manual") "marked manually" else invoice.paidTxId)
                    }
                }
                QrCode(data = link, size = 128.dp)
            }
            DimText("Address")
            MonoText(invoice.address, fontSize = 11)
            DimText("Payment link")
            MonoText(link, fontSize = 11)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SecondaryButton("Copy link", { onCopy(link, "Payment link copied") }, Modifier.weight(1f))
                SecondaryButton("Copy address", { onCopy(invoice.address, "Address copied") }, Modifier.weight(1f))
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (invoice.status == "open") {
                    SecondaryButton("Mark paid", { controller.markInvoicePaid(invoice.id) }, Modifier.weight(1f))
                    SecondaryButton("Cancel", { controller.toggleInvoiceCancelled(invoice.id) }, Modifier.weight(1f))
                } else if (invoice.status == "cancelled") {
                    SecondaryButton("Reopen", { controller.toggleInvoiceCancelled(invoice.id) }, Modifier.weight(1f))
                }
                if (invoice.status != "open") {
                    SecondaryButton("Delete", onDelete, Modifier.weight(1f))
                }
            }
        }
    }
}

@Composable
private fun InvoiceRow(label: String, value: String) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.width(78.dp))
        Text(value, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
    }
}

@Composable
private fun InvoiceListRow(invoice: Invoice, onView: () -> Unit, onDelete: () -> Unit) {
    AnonCard {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "${formatXmr(invoice.amountAtomic)} XMR" + if (invoice.note.isNotBlank()) " — ${invoice.note}" else "",
                    style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.weight(1f),
                )
                SmallPill(statusLabel(invoice.status), statusColor(invoice.status))
            }
            DimText("${formatTimestamp(invoice.createdAt)} · subaddress #${invoice.addressIndex}")
            MonoText(shortAddress(invoice.address, 18, 12), fontSize = 11)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SecondaryButton("View", onView)
                SecondaryButton("Delete", onDelete)
            }
        }
    }
}

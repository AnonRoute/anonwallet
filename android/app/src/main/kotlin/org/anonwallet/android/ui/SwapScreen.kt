package org.anonwallet.android.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.anonwallet.android.core.SwapClient
import org.anonwallet.android.core.WalletController
import org.anonwallet.android.core.formatXmrShort
import org.anonwallet.android.core.parseXmrToAtomic
import org.anonwallet.android.core.shortAddress
import org.anonwallet.android.core.validateMainnetAddress
import org.json.JSONObject
import java.math.BigDecimal
import java.math.RoundingMode

data class SwapCoin(val ticker: String, val network: String, val name: String, val memo: Boolean) {
    val id: String get() = "$ticker:$network"
    val display: String get() = "$name (${ticker.uppercase()}) · $network"
}

private val DEFAULT_SWAP_COINS = listOf(
    SwapCoin("xmr", "Mainnet", "Monero", false),
    SwapCoin("btc", "Mainnet", "Bitcoin", false),
    SwapCoin("eth", "Mainnet", "Ethereum", false),
)

private fun findCoin(coins: List<SwapCoin>, ticker: String, network: String): SwapCoin {
    val t = ticker.lowercase()
    val n = network.ifBlank { "Mainnet" }
    return coins.firstOrNull { it.ticker == t && it.network == n }
        ?: coins.firstOrNull { it.ticker == t }
        ?: SwapCoin(t, n, t.uppercase(), false)
}

private fun jsonString(obj: JSONObject, key: String, fallback: String = ""): String {
    if (!obj.has(key) || obj.isNull(key)) return fallback
    return obj.optString(key, fallback)
}

@Composable
private fun AssetPicker(
    label: String,
    selected: SwapCoin,
    coins: List<SwapCoin>,
    enabled: Boolean,
    onSelect: (SwapCoin) -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    Box(Modifier.fillMaxWidth()) {
        SecondaryButton(
            text = "$label: ${selected.display} ▾",
            onClick = { open = true },
            enabled = enabled,
            modifier = Modifier.fillMaxWidth(),
        )
        DropdownMenu(
            expanded = open,
            onDismissRequest = { open = false },
            modifier = Modifier.heightIn(max = 420.dp),
        ) {
            coins.forEach { coin ->
                DropdownMenuItem(
                    text = { Text(coin.display) },
                    onClick = {
                        open = false
                        onSelect(coin)
                    },
                )
            }
        }
    }
}

@Composable
private fun OrderRow(label: String, value: String, mono: Boolean = false) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(
            label,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.width(96.dp),
        )
        Text(
            value,
            style = if (mono) MaterialTheme.typography.bodySmall.copy(fontFamily = FontFamily.Monospace)
            else MaterialTheme.typography.bodySmall,
            modifier = Modifier.weight(1f),
        )
    }
}

@Composable
fun SwapScreen(controller: WalletController, onBack: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var coins by remember { mutableStateOf(DEFAULT_SWAP_COINS) }
    var fromId by remember { mutableStateOf("xmr:Mainnet") }
    var toId by remember { mutableStateOf("btc:Mainnet") }
    var amount by remember { mutableStateOf("") }
    var privacyOnly by remember { mutableStateOf(true) }
    var status by remember { mutableStateOf<String?>(null) }
    var endpointText by remember { mutableStateOf("AnonRoute") }
    var loadingCoins by remember { mutableStateOf(false) }
    var loadingQuotes by remember { mutableStateOf(false) }
    var creating by remember { mutableStateOf(false) }
    var routes by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
    var selectedIndex by remember { mutableStateOf(-1) }
    var dest by remember { mutableStateOf("") }
    var refund by remember { mutableStateOf("") }
    var memo by remember { mutableStateOf("") }
    var order by remember { mutableStateOf<JSONObject?>(null) }
    var orderError by remember { mutableStateOf<String?>(null) }
    var orderEndpoint by remember { mutableStateOf("AnonRoute") }
    var activeFromTicker by remember { mutableStateOf("XMR") }
    var activeToTicker by remember { mutableStateOf("BTC") }

    val walletAddress = controller.ledger?.publicAddress?.address
        ?: controller.subaddresses().firstOrNull()?.publicAddress?.address.orEmpty()
    val ledger = controller.ledger
    val availableXmr = if (ledger != null) {
        ledger.getBalance().unlockedAmountAt(ledger.checkedAt).atomicUnits
    } else 0L
    val fromCoin = findCoin(coins, fromId.substringBefore(":"), fromId.substringAfter(":", "Mainnet"))
    val toCoin = findCoin(coins, toId.substringBefore(":"), toId.substringAfter(":", "Mainnet"))

    LaunchedEffect(Unit) {
        loadingCoins = true
        try {
            val (list, ep) = SwapClient.getCoins(controller.useTor)
            val loaded = list.map { obj ->
                val ticker = obj.optString("ticker").lowercase()
                SwapCoin(
                    ticker = ticker,
                    network = obj.optString("network").ifBlank { "Mainnet" },
                    name = obj.optString("name").ifBlank { ticker.uppercase() },
                    memo = obj.optBoolean("memo", false),
                )
            }.filter { it.ticker.isNotBlank() }.distinctBy { it.id }
            if (loaded.isNotEmpty()) {
                coins = loaded
                endpointText = SwapClient.endpointText(ep)
            }
        } catch (ce: CancellationException) {
            throw ce
        } catch (t: Throwable) {
            status = "Could not load swap currencies: ${t.message ?: "network error"}"
        } finally {
            loadingCoins = false
        }
    }

    LaunchedEffect(controller.swapOrderId) {
        val id = controller.swapOrderId
        if (id.isBlank()) {
            order = null
            return@LaunchedEffect
        }
        while (isActive) {
            try {
                val (o, ep) = SwapClient.getOrder(controller.useTor, id)
                order = o
                orderEndpoint = SwapClient.endpointText(ep)
                orderError = null
                val ft = jsonString(o, "fromTicker")
                val tt = jsonString(o, "toTicker")
                if (ft.isNotBlank()) activeFromTicker = ft.uppercase()
                if (tt.isNotBlank()) activeToTicker = tt.uppercase()
                if (SwapClient.isTerminal(o.optString("status"))) break
            } catch (ce: CancellationException) {
                throw ce
            } catch (t: Throwable) {
                orderError = t.message ?: "Could not read the swap order"
            }
            delay(5_000)
        }
    }

    fun fetchQuotes() {
        if (loadingQuotes) return
        val from = findCoin(coins, fromId.substringBefore(":"), fromId.substringAfter(":", "Mainnet"))
        val to = findCoin(coins, toId.substringBefore(":"), toId.substringAfter(":", "Mainnet"))
        if (from.id == to.id) {
            status = "Choose two different assets to swap."
            return
        }
        val amountAtomic = parseXmrToAtomic(amount)
        val numeric = amount.trim().replace(",", "").toDoubleOrNull()
        if (numeric == null || !numeric.isFinite() || numeric <= 0.0) {
            status = "Enter an amount greater than zero."
            return
        }
        if (from.ticker == "xmr" && (amountAtomic == null || amountAtomic <= 0)) {
            status = "Enter a valid XMR amount (up to 12 decimals)."
            return
        }
        loadingQuotes = true
        status = null
        routes = emptyList()
        selectedIndex = -1
        scope.launch {
            try {
                val (found, ep) = SwapClient.getQuote(
                    useTor = controller.useTor,
                    fromTicker = from.ticker,
                    fromNetwork = from.network,
                    toTicker = to.ticker,
                    toNetwork = to.network,
                    amountText = amount,
                    privacyOnly = privacyOnly,
                )
                routes = found
                endpointText = SwapClient.endpointText(ep)
                if (found.isEmpty()) {
                    status = "No routes available for this pair and amount. Try another amount or turn off the privacy-only filter."
                }
            } catch (ce: CancellationException) {
                throw ce
            } catch (t: Throwable) {
                status = t.message ?: "Could not get quotes."
            } finally {
                loadingQuotes = false
            }
        }
    }

    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxSize()) {
            TopBar(title = "Swap", subtitle = "Private swaps powered by AnonRoute", onBack = onBack)
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(horizontal = 16.dp, vertical = 4.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                if (!controller.useTor) {
                    AnonCard {
                        DimText(
                            "Tor is currently disabled, but AnonRoute does not store any IPs or personal information.",
                            modifier = Modifier.padding(12.dp),
                        )
                    }
                }
                ErrorBanner(status, onDismiss = { status = null })

                val currentOrder = order
                if (controller.swapOrderId.isNotBlank() && currentOrder == null) {
                    AnonCard {
                        Row(
                            modifier = Modifier.padding(14.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                            Spacer(Modifier.width(10.dp))
                            DimText(orderError ?: "Loading swap order…")
                        }
                    }
                } else if (currentOrder != null) {
                    val orderStatus = jsonString(currentOrder, "status", "WAITING")
                    val fromT = jsonString(currentOrder, "fromTicker").ifBlank { activeFromTicker }.uppercase()
                    val toT = jsonString(currentOrder, "toTicker").ifBlank { activeToTicker }.uppercase()
                    val deposit = jsonString(currentOrder, "depositAddress")
                    val depositAmount = currentOrder.opt("depositAmount")?.takeIf { it != JSONObject.NULL }
                        ?: currentOrder.opt("fromAmount")
                    val toAmount = currentOrder.opt("toAmount")?.takeIf { it != JSONObject.NULL }
                    val depositMemo = jsonString(currentOrder, "depositMemo")
                    val orderId = jsonString(currentOrder, "id").ifBlank { controller.swapOrderId }
                    val color = when (orderStatus.uppercase()) {
                        "FINISHED" -> AnonColors.Green
                        "FAILED", "EXPIRED", "REFUNDED", "HALTED", "PARTIAL" -> AnonColors.Amber
                        else -> MaterialTheme.colorScheme.primary
                    }
                    AnonCard {
                        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("Swap order", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                                SmallPill(SwapClient.statusLabel(orderStatus), color)
                            }
                            val hint = SwapClient.statusHint(orderStatus)
                            if (hint.isNotBlank()) DimText(hint)
                            if (depositAmount != null) {
                                OrderRow("Send", "${SwapClient.formatAmount(depositAmount)} $fromT", mono = true)
                            }
                            if (deposit.isNotBlank()) {
                                Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                                    QrCode(deposit, size = 150.dp)
                                }
                                DimText("Deposit address")
                                MonoText(deposit, fontSize = 11)
                                SecondaryButton(
                                    text = "Copy deposit address",
                                    onClick = { copyToClipboard(context, deposit, "Deposit address copied") },
                                    modifier = Modifier.fillMaxWidth(),
                                )
                            }
                            if (depositMemo.isNotBlank()) {
                                OrderRow("Memo / tag", depositMemo, mono = true)
                                SecondaryButton(
                                    text = "Copy memo / tag",
                                    onClick = { copyToClipboard(context, depositMemo, "Memo copied") },
                                    modifier = Modifier.fillMaxWidth(),
                                )
                            }
                            if (toAmount != null) {
                                OrderRow("You receive", "${SwapClient.formatAmount(toAmount)} $toT", mono = true)
                            }
                            OrderRow("Order ID", orderId, mono = true)
                            val refundAddress = jsonString(currentOrder, "refundAddress")
                            if (refundAddress.isNotBlank()) {
                                OrderRow("Refund address", shortAddress(refundAddress, 12, 8), mono = true)
                            }
                            DimText(orderEndpoint)
                            if (orderError != null) {
                                DimText("Status check failed: $orderError", color = AnonColors.Amber)
                            }
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                SecondaryButton(
                                    text = "Copy order ID",
                                    onClick = { copyToClipboard(context, orderId, "Order ID copied") },
                                    modifier = Modifier.weight(1f),
                                )
                                SecondaryButton(
                                    text = "Refresh",
                                    onClick = {
                                        val id = controller.swapOrderId
                                        if (id.isNotBlank()) {
                                            scope.launch {
                                                try {
                                                    val (o, ep) = SwapClient.getOrder(controller.useTor, id)
                                                    order = o
                                                    orderEndpoint = SwapClient.endpointText(ep)
                                                    orderError = null
                                                } catch (ce: CancellationException) {
                                                    throw ce
                                                } catch (t: Throwable) {
                                                    orderError = t.message ?: "Status check failed"
                                                }
                                            }
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                            if (SwapClient.isTerminal(orderStatus)) {
                                PrimaryButton(
                                    text = "Start a new swap",
                                    onClick = {
                                        controller.rememberSwapOrder(null)
                                        order = null
                                        orderError = null
                                        status = null
                                    },
                                    modifier = Modifier.fillMaxWidth(),
                                )
                            }
                        }
                    }
                }

                AnonCard {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        CardTitle("New swap")
                        AssetPicker("From", fromCoin, coins, enabled = !loadingQuotes && !creating) { coin ->
                            fromId = coin.id
                            routes = emptyList()
                            selectedIndex = -1
                            status = null
                        }
                        LabeledField(
                            value = amount,
                            onValueChange = { amount = it.filter { ch -> ch.isDigit() || ch == '.' }.take(20) },
                            label = "Amount to send (${fromCoin.ticker.uppercase()})",
                            placeholder = "0.0",
                            keyboardType = KeyboardType.Decimal,
                            enabled = !loadingQuotes && !creating,
                            trailing = if (fromCoin.ticker == "xmr") {
                                {
                                    TextButton(
                                        enabled = availableXmr > 0 && !loadingQuotes && !creating,
                                        onClick = { amount = formatXmrShort(availableXmr, decimals = 12) },
                                    ) { Text("Max", fontSize = 12.sp) }
                                }
                            } else null,
                        )
                        if (fromCoin.ticker == "xmr" && ledger != null) {
                            DimText("Available: ${formatXmrShort(availableXmr)} XMR")
                        }
                        AssetPicker("To", toCoin, coins, enabled = !loadingQuotes && !creating) { coin ->
                            toId = coin.id
                            routes = emptyList()
                            selectedIndex = -1
                            status = null
                        }
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Switch(
                                checked = privacyOnly,
                                onCheckedChange = { privacyOnly = it },
                                enabled = !loadingQuotes && !creating,
                            )
                            Spacer(Modifier.width(10.dp))
                            DimText(
                                "Privacy-focused providers only (KYC A). Turn off to include more providers.",
                                modifier = Modifier.weight(1f),
                            )
                        }
                        PrimaryButton(
                            text = "Get quotes",
                            onClick = { fetchQuotes() },
                            enabled = amount.isNotBlank() && fromId != toId && !loadingQuotes && !creating,
                            loading = loadingQuotes,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        if (loadingCoins) DimText("Loading supported currencies…")
                        DimText("Quotes come from AnonRoute, a non-custodial swap router. The swap pays out to the address you enter after choosing a route.")
                    }
                }

                if (loadingQuotes) {
                    Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.padding(4.dp)) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                        Spacer(Modifier.width(10.dp))
                        DimText("Requesting quotes from AnonRoute…")
                    }
                }

                if (routes.isNotEmpty()) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Quotes", style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                        Text("${routes.size} route(s) · ${endpointText}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    routes.take(10).forEachIndexed { index, route ->
                        val fromT = jsonString(route, "fromTicker").uppercase()
                        val toT = jsonString(route, "toTicker").uppercase()
                        val fromN = jsonString(route, "fromNetwork")
                        val toN = jsonString(route, "toNetwork")
                        val amountFrom = route.opt("amountFrom")
                        val amountTo = route.opt("amountTo")
                        val rate = try {
                            BigDecimal(amountTo.toString())
                                .divide(BigDecimal(amountFrom.toString()), 8, RoundingMode.HALF_UP)
                                .stripTrailingZeros().toPlainString()
                        } catch (_: Exception) {
                            "—"
                        }
                        val provider = jsonString(route, "provider", "Provider")
                        val eta = route.optInt("etaMinutes", 0)
                        val spread = route.opt("feePercent")?.takeIf { it != JSONObject.NULL }
                        val kyc = jsonString(route, "kyc").ifBlank { "unrated" }
                        val logs = jsonString(route, "logPolicy").ifBlank { "?" }
                        val minA = route.opt("minAmount")?.takeIf { it != JSONObject.NULL }
                        val maxA = route.opt("maxAmount")?.takeIf { it != JSONObject.NULL }
                        val limits = "${minA?.let { SwapClient.formatAmount(it) } ?: "—"} – ${maxA?.let { SwapClient.formatAmount(it) } ?: "—"} $fromT"
                        val selected = index == selectedIndex
                        AnonCard {
                            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(provider, style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                                    if (route.optBoolean("recommended")) {
                                        SmallPill("Best", AnonColors.Green)
                                    }
                                }
                                Text(
                                    "You receive: ${SwapClient.formatAmount(amountTo)} $toT",
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = FontWeight.Bold,
                                    fontSize = 16.sp,
                                    color = MaterialTheme.colorScheme.primary,
                                )
                                DimText("Send: ${SwapClient.formatAmount(amountFrom)} $fromT")
                                DimText("Rate: 1 $fromT ≈ $rate $toT")
                                DimText(
                                    "ETA: ${if (eta > 0) "~$eta min" else "—"} · Spread: " +
                                        (spread?.let { "${SwapClient.formatAmount(it)}%" } ?: "—") +
                                        " · KYC $kyc · Logs $logs",
                                )
                                DimText("Limits: $limits" + if (route.optBoolean("fixed")) " · Fixed rate" else "")
                                if (selected) {
                                    DimText("Selected — fill in the order details below.", color = AnonColors.Teal)
                                } else {
                                    SecondaryButton(
                                        text = "Select route",
                                        onClick = {
                                            selectedIndex = index
                                            dest = if (toT == "XMR" && toN in listOf("Mainnet", "")) walletAddress else ""
                                            refund = if (fromT == "XMR" && fromN in listOf("Mainnet", "")) walletAddress else ""
                                            memo = ""
                                            status = null
                                        },
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                }
                            }
                        }

                        if (selected) {
                            val toCoinInfo = findCoin(coins, toT, toN)
                            val targetIsXmr = toT == "XMR" && (toN.isBlank() || toN == "Mainnet")
                            AnonCard {
                                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                    CardTitle("Swap ${SwapClient.formatAmount(amountFrom)} $fromT → ${SwapClient.formatAmount(amountTo)} $toT")
                                    DimText("$provider · KYC $kyc · Logs $logs · ETA ~${if (eta > 0) "$eta min" else "?"} · Spread ${spread?.let { "${SwapClient.formatAmount(it)}%" } ?: "—"}")
                                    LabeledField(
                                        value = dest,
                                        onValueChange = { dest = it.trim() },
                                        label = if (targetIsXmr) "Your Monero receiving address" else "Your $toT receiving address ($toN)",
                                        placeholder = if (targetIsXmr) "4… or 8… Monero address" else "$toT address",
                                        enabled = !creating,
                                    )
                                    if (fromT == "XMR") {
                                        LabeledField(
                                            value = refund,
                                            onValueChange = { refund = it.trim() },
                                            label = "XMR refund address (optional, recommended)",
                                            placeholder = "4… or 8… Monero address",
                                            enabled = !creating,
                                        )
                                    } else {
                                        LabeledField(
                                            value = refund,
                                            onValueChange = { refund = it.trim() },
                                            label = "$fromT refund address (optional, recommended)",
                                            placeholder = "Your $fromT address for refunds",
                                            enabled = !creating,
                                        )
                                    }
                                    if (toCoinInfo.memo) {
                                        LabeledField(
                                            value = memo,
                                            onValueChange = { memo = it.take(120) },
                                            label = "Destination memo / tag (required)",
                                            enabled = !creating,
                                        )
                                    }
                                    PrimaryButton(
                                        text = "Create swap order",
                                        onClick = {
                                            if (creating) return@PrimaryButton
                                            val address = dest.trim()
                                            var error: String? = null
                                            if (targetIsXmr) {
                                                error = validateMainnetAddress(address)
                                            } else if (address.length < 10 || address.any { it.isWhitespace() }) {
                                                error = "Enter your $toT receiving address."
                                            }
                                            if (error == null && refund.isNotBlank() && fromT == "XMR") {
                                                validateMainnetAddress(refund.trim())?.let { error = "Refund address: $it" }
                                            }
                                            if (error == null && toCoinInfo.memo && memo.isBlank()) {
                                                error = "Enter the destination memo / tag for this network."
                                            }
                                            if (error != null) {
                                                status = error
                                                return@PrimaryButton
                                            }
                                            val token = jsonString(route, "quoteToken")
                                            if (token.isBlank()) {
                                                status = "This quote has no token; request new quotes."
                                                return@PrimaryButton
                                            }
                                            creating = true
                                            status = "Creating swap order…"
                                            scope.launch {
                                                try {
                                                    val (data, ep) = SwapClient.createOrder(
                                                        useTor = controller.useTor,
                                                        quoteToken = token,
                                                        address = address,
                                                        refundAddress = refund.trim().ifBlank { null },
                                                        addressMemo = memo.trim().ifBlank { null },
                                                    )
                                                    endpointText = SwapClient.endpointText(ep)
                                                    activeFromTicker = fromT
                                                    activeToTicker = toT
                                                    val id = data.optString("id")
                                                    order = data
                                                    orderEndpoint = endpointText
                                                    controller.rememberSwapOrder(id)
                                                    selectedIndex = -1
                                                    routes = emptyList()
                                                    status = null
                                                    try {
                                                        val (fresh, ep2) = SwapClient.getOrder(controller.useTor, id)
                                                        order = fresh
                                                        orderEndpoint = SwapClient.endpointText(ep2)
                                                    } catch (_: Throwable) {
                                                    }
                                                } catch (ce: CancellationException) {
                                                    throw ce
                                                } catch (t: Throwable) {
                                                    status = "Could not create the order: ${t.message ?: "network error"}"
                                                } finally {
                                                    creating = false
                                                }
                                            }
                                        },
                                        enabled = !creating,
                                        loading = creating,
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                    DimText("After creating the order you will receive a deposit address and exact amount to send. Your funds are never held by AnonWallet.")
                                }
                            }
                        }
                    }
                    if (routes.size > 10) {
                        DimText("Showing the top 10 of ${routes.size} routes. Narrow the amount or filter to see better matches.")
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
        }
    }
}

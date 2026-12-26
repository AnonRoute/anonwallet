package org.anonwallet.android.ui

import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import im.molly.monero.sdk.FeePriority
import im.molly.monero.sdk.PendingTransfer
import kotlinx.coroutines.launch
import org.anonwallet.android.core.WalletController
import org.anonwallet.android.core.formatXmr
import org.anonwallet.android.core.formatXmrShort
import org.anonwallet.android.core.parsePaymentInput
import org.anonwallet.android.core.parseXmrToAtomic
import org.anonwallet.android.core.shortAddress
import org.anonwallet.android.core.validateMainnetAddress

@Composable
fun SendTab(controller: WalletController) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var recipient by remember { mutableStateOf("") }
    var amount by remember { mutableStateOf("") }
    var transferNote by remember { mutableStateOf("") }
    var priority by remember { mutableStateOf(FeePriority.Medium) }
    var pending by remember { mutableStateOf<PendingTransfer?>(null) }
    var showReview by remember { mutableStateOf(false) }
    var askPassword by remember { mutableStateOf(false) }
    var preparing by remember { mutableStateOf(false) }
    var sending by remember { mutableStateOf(false) }
    var success by remember { mutableStateOf<String?>(null) }

    DisposableEffect(Unit) {
        onDispose {
            runCatching { pending?.close() }
        }
    }

    val ledger = controller.ledger
    val available = if (ledger != null) ledger.getBalance().unlockedAmountAt(ledger.checkedAt).atomicUnits else 0L
    val parsedInput = parsePaymentInput(recipient)
    val addressError = if (recipient.isBlank()) null else validateMainnetAddress(parsedInput.address)
    val amountAtomic = parseXmrToAtomic(amount) ?: parsedInput.amountAtomic
    val amountError = if (amount.isNotBlank() && parseXmrToAtomic(amount) == null) "Enter a valid XMR amount (up to 12 decimals)" else null
    val canReview = recipient.isNotBlank() && addressError == null && amountAtomic != null && amountAtomic > 0 && ledger != null && !preparing

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Column {
            Text("Send Monero", style = MaterialTheme.typography.titleLarge)
            DimText("Available: ${formatXmrShort(available)} XMR")
        }
        if (controller.ledger == null) {
            DimText("Opening wallet… wait until the balance has loaded before sending.")
        }
        ErrorBanner(controller.error, onDismiss = { controller.clearError() })
        if (success != null) {
            AnonCard {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Transaction submitted", color = AnonColors.Green, fontWeight = FontWeight.SemiBold)
                    DimText(success ?: "")
                    TextButton(onClick = { success = null }) { Text("Send another") }
                }
            }
        }

        AnonCard {
            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                LabeledField(
                    value = recipient,
                    onValueChange = { recipient = it; controller.error = null },
                    label = "Recipient address or monero: link",
                    placeholder = "4… or 8… address",
                    singleLine = false,
                    minLines = 2,
                    isError = addressError != null,
                    supportingText = addressError,
                    enabled = !preparing && !sending,
                    trailing = {
                        TextButton(
                            enabled = !preparing && !sending,
                            onClick = {
                                val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                val text = clipboard.primaryClip?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
                                if (text.isNotBlank()) {
                                    val parsed = parsePaymentInput(text)
                                    recipient = parsed.address
                                    if (!parsed.amountAtomic.isNullOrZeroPositive() && amount.isBlank()) {
                                        amount = formatXmr(parsed.amountAtomic!!)
                                    }
                                    transferNote = parsed.note
                                    controller.error = null
                                }
                            },
                        ) { Text("Paste", fontSize = 12.sp) }
                    },
                )
                if (transferNote.isNotBlank()) {
                    DimText("Note from payment link: $transferNote")
                }
                LabeledField(
                    value = amount,
                    onValueChange = { amount = it.filter { ch -> ch.isDigit() || ch == '.' }.take(20) },
                    label = "Amount (XMR)",
                    placeholder = "0.000000000000",
                    keyboardType = KeyboardType.Decimal,
                    enabled = !preparing && !sending,
                    isError = amountError != null,
                    supportingText = amountError,
                )
                Text("Priority", style = MaterialTheme.typography.bodyMedium)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    PriorityChip("Low Fee", FeePriority.Low, priority) { priority = it }
                    PriorityChip("Standard", FeePriority.Medium, priority) { priority = it }
                    PriorityChip("Fast", FeePriority.High, priority) { priority = it }
                }
                PrimaryButton(
                    text = "Review transaction",
                    onClick = {
                        if (!canReview || preparing) return@PrimaryButton
                        preparing = true
                        controller.error = null
                        scope.launch {
                            val p = controller.createPendingPayment(recipient, amount, priority)
                            preparing = false
                            if (p != null) {
                                pending = p
                                showReview = true
                            }
                        }
                    },
                    enabled = canReview,
                    loading = preparing,
                    modifier = Modifier.fillMaxWidth(),
                )
                DimText("You will see the exact network fee before anything is sent, and you must confirm with your password.")
            }
        }
        DimText("Watch-only wallets are not supported on Android yet. Never send to an address you have not verified.")
        Spacer(Modifier.height(8.dp))
    }

    val review = pending
    if (showReview && review != null) {
        val fee = review.fee.atomicUnits
        val sendingAtomic = review.amount.atomicUnits
        AlertDialog(
            onDismissRequest = {
                if (!sending) {
                    runCatching { review.close() }
                    pending = null
                    showReview = false
                }
            },
            shape = RoundedCornerShape(22.dp),
            title = { Text("Confirm transfer", style = MaterialTheme.typography.titleLarge) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    ReviewRow("To", shortAddress(parsedInput.address, 14, 10))
                    MonoText(parsedInput.address, fontSize = 11)
                    ReviewRow("Amount", "${formatXmr(sendingAtomic)} XMR")
                    ReviewRow("Network fee", "${formatXmr(fee)} XMR")
                    ReviewRow("Total", "${formatXmr(sendingAtomic + fee)} XMR")
                    ReviewRow("Priority", when (priority) {
                        FeePriority.Low -> "Low Fee"
                        FeePriority.Medium -> "Standard"
                        FeePriority.High -> "Fast"
                        FeePriority.Urgent -> "Urgent"
                    })
                    DimText("Transactions: ${review.txCount} · Fee is paid to the Monero network, not to AnonWallet.")
                    DimText("Send only to a Monero mainnet address. Blockchain transactions cannot be reversed.")
                }
            },
            confirmButton = {
                Button(
                    enabled = !sending,
                    onClick = {
                        showReview = false
                        askPassword = true
                    },
                ) { Text("Confirm & send") }
            },
            dismissButton = {
                TextButton(
                    enabled = !sending,
                    onClick = {
                        runCatching { review.close() }
                        pending = null
                        showReview = false
                    },
                ) { Text("Cancel") }
            },
        )
    }

    if (askPassword && pending != null) {
        PasswordConfirmDialog(
            title = "Confirm with password",
            message = "Enter your wallet password to sign and send ${formatXmr(review?.amount?.atomicUnits ?: 0)} XMR.",
            confirmLabel = "Sign & send",
            destructive = true,
            verify = { password -> controller.checkPassword(password) },
            onVerified = {
                askPassword = false
                val toCommit = pending
                if (toCommit != null) {
                    sending = true
                    scope.launch {
                        val ok = controller.commitPendingTransfer(toCommit)
                        sending = false
                        pending = null
                        if (ok) {
                            success = "Transaction submitted to the Monero network. It will appear in History once confirmed."
                            recipient = ""
                            amount = ""
                            transferNote = ""
                        }
                    }
                }
            },
            onDismiss = {
                askPassword = false
                showReview = true
            },
        )
    }
}

private fun Long?.isNullOrZeroPositive(): Boolean = this == null || this <= 0L

@Composable
private fun RowScope.PriorityChip(
    label: String,
    value: FeePriority,
    selected: FeePriority,
    onSelect: (FeePriority) -> Unit,
) {
    // Size the label in dp (not scaled sp) and keep it on one line so
    // "Standard" fits even when the system font size is set large.
    val labelSize = with(LocalDensity.current) { 12.dp.toSp() }
    FilterChip(
        selected = selected == value,
        onClick = { onSelect(value) },
        label = {
            Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
                Text(
                    text = label,
                    fontSize = labelSize,
                    lineHeight = labelSize,
                    maxLines = 1,
                    softWrap = false,
                    textAlign = TextAlign.Center,
                )
            }
        },
        modifier = Modifier.weight(1f),
    )
}

@Composable
private fun ReviewRow(label: String, value: String) {
    Row(Modifier.fillMaxWidth()) {
        Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.weight(1f))
        Text(value, fontWeight = FontWeight.SemiBold)
    }
}

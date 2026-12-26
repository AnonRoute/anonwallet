package org.anonwallet.android.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import org.anonwallet.android.core.Phase
import org.anonwallet.android.core.WalletController
import java.time.LocalDate
import kotlin.random.Random

@Composable
private fun ScreenSurface(content: @Composable () -> Unit) {
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { content() }
}

@Composable
fun WelcomeScreen(controller: WalletController) {
    var mode by remember { mutableStateOf("welcome") }
    when (mode) {
        "create" -> CreateWalletScreen(controller, onBack = { mode = "welcome" })
        "restore" -> RestoreWalletScreen(controller, onBack = { mode = "welcome" })
        else -> ScreenSurface {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .verticalScroll(rememberScrollState())
                    .padding(24.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Surface(
                    shape = CircleShape,
                    color = MaterialTheme.colorScheme.primary.copy(alpha = 0.16f),
                    modifier = Modifier.size(82.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Text("A", color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold, fontSize = 36.sp)
                    }
                }
                Spacer(Modifier.height(22.dp))
                Text("AnonWallet", style = MaterialTheme.typography.headlineMedium)
                Spacer(Modifier.height(6.dp))
                DimText(
                    "A private Monero wallet that lives only on this phone. Your keys never leave the device.",
                    center = true,
                )
                Spacer(Modifier.height(28.dp))
                PrimaryButton(
                    text = "Create a new wallet",
                    onClick = { mode = "create" },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(10.dp))
                SecondaryButton(
                    text = "Restore from seed",
                    onClick = { mode = "restore" },
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(26.dp))
                AnonCard {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        CardTitle("Security first")
                        DimText("• Your wallet is encrypted on this device with your password.")
                        DimText("• No accounts, no servers, no tracking.")
                        DimText("• Write down your 25-word seed: it is the only way to recover funds.")
                        DimText("• Changing node never asks for your password again.")
                    }
                }
                Spacer(Modifier.height(12.dp))
                DimText("AnonWallet for Android is free software under GPL-3.0.", center = true, modifier = Modifier.fillMaxWidth())
            }
        }
    }
}

@Composable
private fun CreateWalletScreen(controller: WalletController, onBack: () -> Unit) {
    var name by remember { mutableStateOf("My wallet") }
    var password by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf("") }
    var localError by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val busy = controller.busy
    val mismatch = confirm.isNotEmpty() && password != confirm
    val tooShort = password.isNotEmpty() && password.length < 10

    ScreenSurface {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .imePadding()
                .padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            TopBar(title = "Create wallet", subtitle = "New keys are generated on this device", onBack = onBack)
            ErrorBanner(controller.error ?: localError, onDismiss = { controller.clearError(); localError = null })
            LabeledField(name, { name = it.take(40) }, "Wallet name", enabled = !busy)
            PasswordField(
                value = password,
                onValueChange = { password = it.take(128) },
                label = "Password (at least 10 characters)",
                enabled = !busy,
                isError = tooShort,
                supportingText = if (tooShort) "Use at least 10 characters" else "Used to encrypt the wallet and confirm spending.",
            )
            PasswordField(
                value = confirm,
                onValueChange = { confirm = it.take(128) },
                label = "Confirm password",
                enabled = !busy,
                isError = mismatch,
                supportingText = if (mismatch) "Passwords do not match" else null,
            )
            AnonCard {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    CardTitle("Important")
                    DimText("There is no password recovery. If you forget this password you must restore from your 25-word seed. AnonWallet never sees or stores your password.")
                }
            }
            PrimaryButton(
                text = "Create wallet",
                onClick = {
                    localError = when {
                        password.length < 10 -> "Choose a password with at least 10 characters"
                        password != confirm -> "Passwords do not match"
                        else -> null
                    }
                    if (localError == null) {
                        scope.launch { controller.createWallet(name, password) }
                    }
                },
                enabled = password.isNotEmpty() && confirm.isNotEmpty(),
                loading = busy,
                modifier = Modifier.fillMaxWidth(),
            )
            DimText(
                "Next you will write down your 25-word seed and pass a short verification quiz.",
                center = true,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

@Composable
private fun RestoreWalletScreen(controller: WalletController, onBack: () -> Unit) {
    var name by remember { mutableStateOf("My wallet") }
    var seed by remember { mutableStateOf("") }
    var height by remember { mutableStateOf("") }
    var date by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf("") }
    var localError by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val busy = controller.busy
    val wordCount = seed.trim().split(Regex("\\s+")).count { it.isNotBlank() }
    val mismatch = confirm.isNotEmpty() && password != confirm
    val tooShort = password.isNotEmpty() && password.length < 10

    ScreenSurface {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .imePadding()
                .padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            TopBar(title = "Restore wallet", subtitle = "Recover from your 25-word seed", onBack = onBack)
            ErrorBanner(controller.error ?: localError, onDismiss = { controller.clearError(); localError = null })
            LabeledField(name, { name = it.take(40) }, "Wallet name", enabled = !busy)
            LabeledField(
                value = seed,
                onValueChange = { seed = it.lowercase() },
                label = "25-word recovery seed",
                placeholder = "word1 word2 word3 …",
                enabled = !busy,
                singleLine = false,
                minLines = 3,
                supportingText = "Words: $wordCount / 25",
            )
            LabeledField(
                value = height,
                onValueChange = { height = it.filter { ch -> ch.isDigit() }.take(8) },
                label = "Restore height (optional)",
                placeholder = "e.g. 3200000",
                enabled = !busy,
                keyboardType = KeyboardType.Number,
                supportingText = "Block height when the wallet was created. Speeds up syncing.",
            )
            LabeledField(
                value = date,
                onValueChange = { date = it.take(10) },
                label = "Or creation date (optional, YYYY-MM-DD)",
                placeholder = "e.g. 2024-06-15",
                enabled = !busy,
                supportingText = if (height.isNotEmpty()) "Not used when a restore height is set" else "Used only if no restore height is entered.",
            )
            PasswordField(
                value = password,
                onValueChange = { password = it.take(128) },
                label = "New wallet password (at least 10 characters)",
                enabled = !busy,
                isError = tooShort,
                supportingText = if (tooShort) "Use at least 10 characters" else "Encrypts the restored wallet on this phone.",
            )
            PasswordField(
                value = confirm,
                onValueChange = { confirm = it.take(128) },
                label = "Confirm password",
                enabled = !busy,
                isError = mismatch,
                supportingText = if (mismatch) "Passwords do not match" else null,
            )
            if (height.isEmpty() && date.isBlank()) {
                AnonCard {
                    DimText(
                        "No restore height or date entered: the wallet will scan the whole Monero blockchain from the first block, which can take a very long time on a phone. Enter the wallet's creation date or restore height if you know it.",
                        modifier = Modifier.padding(14.dp),
                    )
                }
            }
            PrimaryButton(
                text = "Restore wallet",
                onClick = {
                    val words = seed.trim().split(Regex("\\s+")).filter { it.isNotBlank() }
                    localError = when {
                        words.size != 25 -> "Enter all 25 seed words"
                        password.length < 10 -> "Choose a password with at least 10 characters"
                        password != confirm -> "Passwords do not match"
                        height.isNotEmpty() && (height.toIntOrNull() ?: 0) <= 0 -> "Restore height must be a positive number"
                        height.isEmpty() && date.isNotBlank() && runCatching { LocalDate.parse(date.trim()) }.isFailure -> "Creation date must be YYYY-MM-DD"
                        else -> null
                    }
                    if (localError == null) {
                        scope.launch {
                            controller.restoreWallet(
                                name = name,
                                password = password,
                                mnemonic = words.joinToString(" "),
                                restoreHeight = height.toIntOrNull(),
                                creationDate = date.takeIf { it.isNotBlank() && height.isEmpty() },
                            )
                        }
                    }
                },
                enabled = !busy,
                loading = busy,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

@Composable
fun UnlockScreen(controller: WalletController) {
    var password by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    ScreenSurface {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .imePadding()
                .padding(24.dp),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Surface(
                shape = CircleShape,
                color = MaterialTheme.colorScheme.primary.copy(alpha = 0.16f),
                modifier = Modifier.size(74.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text("A", color = MaterialTheme.colorScheme.primary, fontWeight = FontWeight.Bold, fontSize = 32.sp)
                }
            }
            Spacer(Modifier.height(18.dp))
            Text("Unlock your wallet", style = MaterialTheme.typography.headlineMedium)
            Spacer(Modifier.height(4.dp))
            DimText(controller.walletName.ifBlank { "AnonWallet" }, center = true)
            Spacer(Modifier.height(22.dp))
            ErrorBanner(controller.error, onDismiss = { controller.clearError() })
            if (controller.backgroundSyncing) {
                Spacer(Modifier.height(8.dp))
                AnonCard {
                    DimText(
                        "Syncing in the background — unlock to see progress.",
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
            PasswordField(
                value = password,
                onValueChange = { password = it.take(128) },
                label = "Password",
                enabled = !controller.busy,
            )
            Spacer(Modifier.height(14.dp))
            PrimaryButton(
                text = "Unlock",
                onClick = { scope.launch { controller.unlock(password) } },
                enabled = password.isNotEmpty() && !controller.busy,
                loading = controller.busy,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(22.dp))
            DimText(
                "Your password decrypts the wallet on this phone. It never leaves the device.",
                center = true,
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

private data class QuizQuestion(val position: Int, val options: List<String>, val answer: String)

private fun buildQuiz(words: List<String>): List<QuizQuestion> {
    if (words.size < 10) return emptyList()
    val random = Random(words.joinToString(" ").hashCode())
    val positions = (words.indices).shuffled(random).take(6).sorted()
    return positions.map { position ->
        val correct = words[position]
        val pool = words.filterIndexed { index, _ -> index != position }.distinct().filter { it != correct }.shuffled(random)
        val options = (listOf(correct) + pool.take(3)).shuffled(random)
        QuizQuestion(position, options, correct)
    }
}

/**
 * Forced seed backup screen: shows the 25 words, then requires a 6-word quiz
 * before the wallet can be used. Shown right after creating a wallet and on
 * every unlock while the backup is still unverified.
 */
@Composable
fun BackupScreen(controller: WalletController) {
    val words = controller.seedWords
    var step by remember { mutableStateOf("show") }
    val questions = remember(words) { buildQuiz(words) }
    val answers = remember(words) { Array(questions.size) { "" } }
    var answersVersion by remember { mutableStateOf(0) }
    var quizError by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    ScreenSurface {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("Back up your seed", style = MaterialTheme.typography.headlineMedium)
            if (words.isEmpty()) {
                ErrorBanner("Could not read the recovery seed. Lock and unlock again.")
                return@Column
            }
            if (step == "show") {
                DimText("These 25 words are the only way to recover your XMR. Write them down on paper in order. Anyone who sees them can steal your funds.")
                AnonCard {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        val rows = (0 until 25).chunked(3)
                        for (row in rows) {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Start) {
                                for (index in row) {
                                    Text(
                                        text = "%2d. %s".format(index + 1, words[index]),
                                        fontFamily = FontFamily.Monospace,
                                        fontSize = 12.sp,
                                        modifier = Modifier.weight(1f),
                                    )
                                }
                                repeat(3 - row.size) { Spacer(Modifier.weight(1f)) }
                            }
                        }
                    }
                }
                AnonCard {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        CardTitle("Keep it safe")
                        DimText("• Never type these words into a website or send them to anyone.")
                        DimText("• Store the paper offline, ideally in two separate places.")
                        DimText("• AnonWallet cannot recover your funds or password for you.")
                    }
                }
                PrimaryButton(
                    text = "I have written down my seed",
                    onClick = { step = "quiz" },
                    modifier = Modifier.fillMaxWidth(),
                )
                DimText("You will answer a 6-word quiz next to confirm your backup.", center = true, modifier = Modifier.fillMaxWidth())
            } else {
                DimText("Confirm you wrote down your seed by selecting the correct word for each position. Guessing is not possible — take your time.")
                ErrorBanner(quizError)
                questions.forEachIndexed { qIndex, question ->
                    AnonCard {
                        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            CardTitle("Word #${question.position + 1}")
                            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                question.options.chunked(2).forEach { pair ->
                                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                        pair.forEach { option ->
                                            val selected = answers[qIndex] == option
                                            FilterChip(
                                                selected = selected,
                                                onClick = {
                                                    answers[qIndex] = option
                                                    answersVersion++
                                                    quizError = null
                                                },
                                                label = { Text(option, fontSize = 13.sp) },
                                                modifier = Modifier.weight(1f),
                                            )
                                        }
                                        if (pair.size == 1) Spacer(Modifier.weight(1f))
                                    }
                                }
                            }
                        }
                    }
                }
                val allAnswered = answers.all { it.isNotEmpty() }
                PrimaryButton(
                    text = "Verify backup",
                    onClick = {
                        answersVersion++
                        val wrong = questions.indices.any { answers[it] != questions[it].answer }
                        if (wrong) {
                            quizError = "Some words are incorrect. Check your written seed and try again."
                        } else {
                            busy = true
                            scope.launch {
                                val ok = controller.completeBackup()
                                busy = false
                                if (!ok) quizError = controller.error ?: "Could not finish setup"
                            }
                        }
                    },
                    enabled = allAnswered && !busy,
                    loading = busy,
                    modifier = Modifier.fillMaxWidth(),
                )
                TextButton(
                    onClick = { step = "show" },
                    enabled = !busy,
                    modifier = Modifier.align(Alignment.CenterHorizontally),
                ) { Text("Show seed words again") }
            }
            // read answersVersion so Compose recomposes when a word is picked
            if (answersVersion < 0) Text("")
        }
    }
}

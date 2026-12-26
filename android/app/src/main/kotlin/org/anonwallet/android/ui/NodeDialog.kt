package org.anonwallet.android.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.launch
import org.anonwallet.android.core.DefaultNodes
import org.anonwallet.android.core.Node
import org.anonwallet.android.core.NodeTestResult
import org.anonwallet.android.core.WalletController

@Composable
fun NodeDialog(controller: WalletController, onDismiss: () -> Unit) {
    val scope = rememberCoroutineScope()
    var host by remember { mutableStateOf(controller.node.host) }
    var port by remember { mutableStateOf(controller.node.port.toString()) }
    var tor by remember { mutableStateOf(controller.useTor) }
    var localError by remember { mutableStateOf<String?>(null) }
    var testing by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var testResult by remember { mutableStateOf<NodeTestResult?>(null) }

    val portNumber = port.toIntOrNull()
    val trimmedHost = host.trim()
    val isOnion = trimmedHost.endsWith(".onion")
    val valid = trimmedHost.isNotBlank() && !trimmedHost.contains(' ') && portNumber != null && portNumber in 1..65535
    val curatedMatch = DefaultNodes.curated.firstOrNull { it.host == trimmedHost && it.port == portNumber }
    val candidate = curatedMatch ?: Node("custom", "Custom node", trimmedHost, portNumber ?: 0, isOnion)

    Dialog(
        onDismissRequest = { if (!saving) onDismiss() },
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Surface(
            modifier = Modifier.fillMaxSize(),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column(Modifier.fillMaxSize().systemBarsPadding().imePadding()) {
                TopBar(
                    title = "Connection details & node",
                    subtitle = "Applied immediately — no password needed",
                    actions = {
                        TextButton(onClick = { if (!saving) onDismiss() }) { Text("Close") }
                    },
                )
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = 16.dp, vertical = 4.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    ErrorBanner(controller.error ?: localError ?: testResult?.takeIf { !it.success }?.message, onDismiss = {
                        controller.clearError(); localError = null; testResult = null
                    })

                    AnonCard {
                        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            CardTitle("Route through Tor (Orbot)")
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Switch(
                                    checked = tor,
                                    onCheckedChange = {
                                        tor = it
                                        testResult = null
                                        localError = null
                                        if (it) scope.launch { controller.probeOrbot() }
                                    },
                                )
                                Spacer(Modifier.width(10.dp))
                                DimText(
                                    "When on, node traffic goes through Orbot's SOCKS proxy at 127.0.0.1:9050. Off = direct connection (the node can see your IP).",
                                    modifier = Modifier.weight(1f),
                                )
                            }
                            DimText(
                                when (controller.torAvailable) {
                                    true -> "Orbot proxy currently reachable on 127.0.0.1:9050."
                                    false -> "Orbot proxy not found on 127.0.0.1:9050. Start Orbot (Tor) before using Tor or onion nodes."
                                    else -> "Start Orbot with its SOCKS proxy enabled to use Tor."
                                },
                                color = when (controller.torAvailable) {
                                    true -> AnonColors.Green
                                    false -> AnonColors.Danger
                                    else -> MaterialTheme.colorScheme.onSurfaceVariant
                                },
                            )
                        }
                    }

                    AnonCard {
                        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            CardTitle("Custom node")
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                LabeledField(
                                    value = host,
                                    onValueChange = { host = it.trim().take(120); testResult = null; localError = null },
                                    label = "Host",
                                    placeholder = "node.example.org",
                                    modifier = Modifier.weight(1f),
                                    isError = trimmedHost.isNotBlank() && trimmedHost.contains(' '),
                                )
                                LabeledField(
                                    value = port,
                                    onValueChange = { port = it.filter { ch -> ch.isDigit() }.take(5); testResult = null; localError = null },
                                    label = "Port",
                                    placeholder = "18089",
                                    modifier = Modifier.width(96.dp),
                                    keyboardType = KeyboardType.Number,
                                    isError = port.isNotBlank() && portNumber !in 1..65535,
                                )
                            }
                            if (curatedMatch != null) {
                                DimText("Matches preset: ${curatedMatch.name}")
                            }
                        }
                    }

                    CardTitle("Preset nodes")
                    AnonCard {
                        Column(Modifier.padding(vertical = 4.dp)) {
                            DefaultNodes.curated.forEach { node ->
                                val selected = node.host == trimmedHost && node.port == portNumber
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(horizontal = 6.dp, vertical = 2.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    RadioButton(
                                        selected = selected,
                                        onClick = {
                                            host = node.host
                                            port = node.port.toString()
                                            testResult = null
                                            localError = null
                                        },
                                    )
                                    Column(Modifier.weight(1f)) {
                                        Text(node.name, style = MaterialTheme.typography.bodyMedium)
                                        DimText(node.address)
                                    }
                                    if (node.onion) {
                                        SmallPill("onion", AnonColors.Amber)
                                    }
                                }
                            }
                        }
                    }

                    if (!valid && (trimmedHost.isNotEmpty() || port.isNotEmpty())) {
                        DimText("Enter a hostname (no spaces) and a port between 1 and 65535.", color = AnonColors.Danger)
                    }

                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        SecondaryButton(
                            text = if (testing) "Testing…" else "Test connection",
                            enabled = valid && !testing && !saving,
                            onClick = {
                                if (!valid) return@SecondaryButton
                                if (isOnion && !tor) {
                                    localError = "Onion nodes require Tor. Turn on Route through Tor first."
                                    return@SecondaryButton
                                }
                                testing = true
                                testResult = null
                                localError = null
                                scope.launch {
                                    testResult = controller.testNode(candidate, tor)
                                    testing = false
                                }
                            },
                            modifier = Modifier.weight(1f),
                        )
                        PrimaryButton(
                            text = if (saving) "Switching…" else "Save & switch",
                            enabled = valid && !saving && !testing,
                            loading = saving,
                            onClick = {
                                if (!valid) return@PrimaryButton
                                if (isOnion && !tor) {
                                    localError = "Onion nodes require Tor. Turn on Route through Tor first."
                                    return@PrimaryButton
                                }
                                saving = true
                                localError = null
                                scope.launch {
                                    if (tor != controller.useTor) controller.setUseTor(tor)
                                    controller.setNode(candidate)
                                    saving = false
                                    onDismiss()
                                }
                            },
                            modifier = Modifier.weight(1f),
                        )
                    }

                    val result = testResult
                    if (result != null) {
                        AnonCard {
                            Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Text(
                                    if (result.success) "Connection OK" else "Connection failed",
                                    color = if (result.success) AnonColors.Green else AnonColors.Danger,
                                    style = MaterialTheme.typography.titleMedium,
                                )
                                DimText(result.message)
                                if (result.success) {
                                    DimText("Latency: ${result.latencyMs} ms")
                                }
                            }
                        }
                    }

                    DimText("A remote node can see your IP address (unless Tor is on) and your view key. Use a node you trust or run your own. Switching applies to the open wallet without asking for your password.")
                    Spacer(Modifier.height(12.dp))
                }
            }
        }
    }
}

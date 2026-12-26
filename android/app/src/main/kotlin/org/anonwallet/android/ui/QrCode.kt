package org.anonwallet.android.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter

/** Renders a QR code locally (no network, no external images). */
@Composable
fun QrCode(data: String, modifier: Modifier = Modifier, size: Dp = 230.dp) {
    val matrix = remember(data) {
        runCatching {
            QRCodeWriter().encode(
                data,
                BarcodeFormat.QR_CODE,
                1,
                1,
                mapOf(EncodeHintType.MARGIN to 0),
            )
        }.getOrNull()
    }
    Box(
        modifier = modifier
            .size(size)
            .clip(RoundedCornerShape(16.dp))
            .background(Color.White)
            .padding(12.dp),
        contentAlignment = Alignment.Center,
    ) {
        if (matrix == null) {
            Text("Could not render QR", color = Color.Black)
            return@Box
        }
        Canvas(Modifier.fillMaxSize()) {
            val columns = matrix.width
            val rows = matrix.height
            val cell = minOf(this.size.width / columns, this.size.height / rows)
            val offsetX = (this.size.width - cell * columns) / 2f
            val offsetY = (this.size.height - cell * rows) / 2f
            for (row in 0 until rows) {
                for (col in 0 until columns) {
                    if (matrix.get(col, row)) {
                        drawRect(
                            color = Color.Black,
                            topLeft = Offset(offsetX + col * cell, offsetY + row * cell),
                            size = Size(cell + 0.35f, cell + 0.35f),
                        )
                    }
                }
            }
        }
    }
}

package org.anonwallet.android.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

object AnonColors {
    val Teal = Color(0xFF2DE2C4)
    val TealDeep = Color(0xFF0E9F8A)
    val TealInk = Color(0xFF04211C)
    val Blue = Color(0xFF62B6FF)
    val BlueDeep = Color(0xFF2563EB)
    val Danger = Color(0xFFFF6B6B)
    val DangerDeep = Color(0xFFB91C1C)
    val Amber = Color(0xFFF0B35B)
    val Green = Color(0xFF4ADE80)
    val GreenDeep = Color(0xFF15803D)

    val DarkBg = Color(0xFF0B1216)
    val DarkPanel = Color(0xFF111C22)
    val DarkPanel2 = Color(0xFF16252D)
    val DarkBorder = Color(0xFF22343E)
    val DarkText = Color(0xFFE6F1F4)
    val DarkDim = Color(0xFF8CA5AE)

    val LightBg = Color(0xFFF4F7F7)
    val LightPanel = Color(0xFFFFFFFF)
    val LightPanel2 = Color(0xFFEEF3F4)
    val LightBorder = Color(0xFFD5E0E4)
    val LightText = Color(0xFF102025)
    val LightDim = Color(0xFF5B737C)
}

val AnonShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp),
    small = RoundedCornerShape(11.dp),
    medium = RoundedCornerShape(15.dp),
    large = RoundedCornerShape(21.dp),
    extraLarge = RoundedCornerShape(28.dp),
)

private val AnonTypography = Typography(
    headlineMedium = TextStyle(fontSize = 26.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.sp),
    titleLarge = TextStyle(fontSize = 20.sp, fontWeight = FontWeight.Bold),
    titleMedium = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.SemiBold),
    bodyLarge = TextStyle(fontSize = 16.sp, lineHeight = 23.sp),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 20.sp),
    labelLarge = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.SemiBold),
)

private val DarkScheme = darkColorScheme(
    primary = AnonColors.Teal,
    onPrimary = AnonColors.TealInk,
    primaryContainer = Color(0xFF123B37),
    onPrimaryContainer = Color(0xFFB8FFF2),
    secondary = AnonColors.Blue,
    onSecondary = Color(0xFF06213A),
    secondaryContainer = Color(0xFF153247),
    onSecondaryContainer = Color(0xFFD5ECFF),
    tertiary = AnonColors.Amber,
    onTertiary = Color(0xFF2B1C00),
    background = AnonColors.DarkBg,
    onBackground = AnonColors.DarkText,
    surface = AnonColors.DarkPanel,
    onSurface = AnonColors.DarkText,
    surfaceVariant = AnonColors.DarkPanel2,
    onSurfaceVariant = AnonColors.DarkDim,
    surfaceContainerLowest = AnonColors.DarkBg,
    surfaceContainerLow = AnonColors.DarkBg,
    surfaceContainer = AnonColors.DarkPanel,
    surfaceContainerHigh = AnonColors.DarkPanel,
    surfaceContainerHighest = AnonColors.DarkPanel2,
    outline = AnonColors.DarkBorder,
    outlineVariant = AnonColors.DarkBorder,
    error = AnonColors.Danger,
    onError = Color(0xFF2B0606),
    errorContainer = Color(0xFF3A1515),
    onErrorContainer = Color(0xFFFFD7D7),
)

private val LightScheme = lightColorScheme(
    primary = AnonColors.TealDeep,
    onPrimary = Color.White,
    primaryContainer = Color(0xFFC9F5EC),
    onPrimaryContainer = Color(0xFF043A32),
    secondary = AnonColors.BlueDeep,
    onSecondary = Color.White,
    secondaryContainer = Color(0xFFDCE8FF),
    onSecondaryContainer = Color(0xFF0B2A5B),
    tertiary = Color(0xFF9A5B00),
    onTertiary = Color.White,
    background = AnonColors.LightBg,
    onBackground = AnonColors.LightText,
    surface = AnonColors.LightPanel,
    onSurface = AnonColors.LightText,
    surfaceVariant = AnonColors.LightPanel2,
    onSurfaceVariant = AnonColors.LightDim,
    surfaceContainerLowest = AnonColors.LightPanel,
    surfaceContainerLow = AnonColors.LightPanel,
    surfaceContainer = AnonColors.LightPanel,
    surfaceContainerHigh = AnonColors.LightPanel,
    surfaceContainerHighest = AnonColors.LightPanel2,
    outline = AnonColors.LightBorder,
    outlineVariant = AnonColors.LightBorder,
    error = AnonColors.DangerDeep,
    onError = Color.White,
    errorContainer = Color(0xFFFFE0E0),
    onErrorContainer = Color(0xFF5B0A0A),
)

@Composable
fun AnonTheme(darkTheme: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = if (darkTheme) DarkScheme else LightScheme,
        shapes = AnonShapes,
        typography = AnonTypography,
        content = content,
    )
}

val MonoStyle: TextStyle
    @Composable get() = MaterialTheme.typography.bodyMedium.copy(fontFamily = FontFamily.Monospace)

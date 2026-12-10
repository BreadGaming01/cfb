package com.chaddifunbank.android.ui.theme

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat

val CfbNavy = Color(0xFF061426)
val CfbDeepBlue = Color(0xFF0A1E34)
val CfbSurface = Color(0xFF102A44)
val CfbCyan = Color(0xFF36C8FF)
val CfbMint = Color(0xFF7DE2D1)
val CfbGold = Color(0xFFFFD166)
val CfbDanger = Color(0xFFFF6B6B)
val CfbText = Color(0xFFEAF6FF)
val CfbMuted = Color(0xFF9CB6CC)

private val DarkColors = darkColorScheme(
    primary = CfbCyan,
    onPrimary = CfbNavy,
    primaryContainer = Color(0xFF0D4A66),
    onPrimaryContainer = CfbText,
    secondary = CfbMint,
    onSecondary = CfbNavy,
    tertiary = CfbGold,
    background = CfbNavy,
    onBackground = CfbText,
    surface = CfbSurface,
    onSurface = CfbText,
    surfaceVariant = CfbDeepBlue,
    onSurfaceVariant = CfbMuted,
    error = CfbDanger,
    outline = Color(0xFF2B4C68),
)

private val LightColors = lightColorScheme(
    primary = Color(0xFF006A8E),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFC6EBFF),
    onPrimaryContainer = Color(0xFF001E2D),
    secondary = Color(0xFF00695C),
    onSecondary = Color.White,
    tertiary = Color(0xFF8A5A00),
    background = Color(0xFFF4F8FC),
    onBackground = Color(0xFF0B1F2F),
    surface = Color.White,
    onSurface = Color(0xFF0B1F2F),
    surfaceVariant = Color(0xFFE3EEF7),
    onSurfaceVariant = Color(0xFF415A6B),
    error = Color(0xFFB3261E),
    outline = Color(0xFFB4C8D8),
)

@Composable
fun CfbTheme(
    darkTheme: Boolean = isSystemInDarkTheme(),
    content: @Composable () -> Unit,
) {
    val colors = if (darkTheme) DarkColors else LightColors
    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = (view.context as Activity).window
            window.statusBarColor = colors.background.toArgb()
            window.navigationBarColor = colors.background.toArgb()
            WindowCompat.getInsetsController(window, view).isAppearanceLightStatusBars = !darkTheme
        }
    }
    MaterialTheme(
        colorScheme = colors,
        typography = CfbTypography,
        shapes = CfbShapes,
        content = content,
    )
}

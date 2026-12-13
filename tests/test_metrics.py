from chess_analyser.metrics import classify, game_accuracy, move_accuracy, win_percent


def test_win_percent_is_symmetric_and_bounded():
    assert win_percent(0) == 50
    assert round(win_percent(300) + win_percent(-300), 6) == 100
    assert win_percent(10000) == win_percent(1000) < 100


def test_move_accuracy():
    assert move_accuracy(60, 70) == 100
    assert move_accuracy(60, 60) == 100
    assert 0 <= move_accuracy(90, 10) < 5
    assert move_accuracy(55, 50) > move_accuracy(55, 40)


def test_classify():
    assert classify(2) is None
    assert classify(6) == "inaccuracy"
    assert classify(12) == "mistake"
    assert classify(40) == "blunder"


def test_game_accuracy_perfect_and_blunder():
    perfect = game_accuracy([20, 25, 20, 30, 25, 30, 20])
    assert perfect["white"] > 95 and perfect["black"] > 95
    # Black hangs a rook on ply 3.
    blunder = game_accuracy([20, 25, 20, 30, 520, 510, 515])
    assert blunder["white"] > 95
    assert blunder["black"] < blunder["white"] - 20
